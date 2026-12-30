#import <CoreML/CoreML.h>
#import <Foundation/Foundation.h>
#include "ane-codec.h"
#include "pipeline-codec.h"
#include "ggml-cpu.h"
#include <algorithm>
#include <cmath>
#include <condition_variable>
#include <list>
#include <thread>
#include <mutex>
#include <filesystem>
#include <fstream>
#include <sys/file.h>
#include <sys/clonefile.h>
#include <cstring>
#include <chrono>
#include <memory>
#include <stdexcept>

namespace {
using namespace std;
namespace fs = std::filesystem;
using Shape = vector<int>;
using Half = _Float16;

void require(bool ok, const char * message) {
    if (!ok) throw runtime_error(message);
}

// Minimal protobuf wire encoder. All MIL integers used here are nonnegative.
string varint(uint64_t v) {
    string r;
    while (v >= 128) {
        r.push_back(char((v & 127) | 128));
        v >>= 7;
    }
    r.push_back(char(v));
    return r;
}
string number(int field, uint64_t n) { return varint(field << 3) + varint(n); }
string bytes(int field, const string & data) {
    return varint((field << 3) | 2) + varint(data.size()) + data;
}
string entry(int field, const string & key, const string & value) {
    return bytes(field, bytes(1,key) + bytes(2,value));
}

enum MilType { StringType=2, HalfType=10, IntType=23 };
string tensorType(int type, const Shape & dims) {
    string b = number(1,type) + number(2,dims.size());
    for (int n : dims) b += bytes(3,bytes(1,number(1,n)));
    return bytes(1,b);
}
string named(const string & name, int type, const Shape & dims) {
    return bytes(1,name) + bytes(2,tensorType(type,dims));
}
string feature(const string & name, const Shape & dims) {
    string a;
    for (int n : dims) a += number(1,n);
    return bytes(1,name) + bytes(3,bytes(5,a + number(2,65552)));
}

struct Blob {
    ofstream file;
    uint32_t count = 0;
    explicit Blob(const fs::path & path) {
        file.exceptions(ios::failbit | ios::badbit);
        file.open(path,ios::binary);
        file.seekp(64);
    }
    uint64_t add(const vector<Half> & data) {
        uint64_t pos = (uint64_t(file.tellp()) + 63) & ~uint64_t(63);
        // MILBlob v2 little-endian metadata and 64-byte aligned payload.
        uint64_t header[8] = {0x00000001deadbeefULL, data.size()*2, pos+64};
        file.seekp(pos);
        file.write((char*)header,64);
        file.write((const char*)data.data(),data.size()*2);
        ++count;
        return pos;
    }
    void finish() {
        uint32_t header[16] = {count,2};
        file.seekp(0);
        file.write((char*)header,64);
        file.close();
    }
};

struct Program {
    const GGUFModel & gf;
    Blob blob;
    string block = bytes(2,"y");
    int serial = 0;
    int width;
    // Power-of-two post-conv gain keeps quiet output above FP16 underflow.
    // Scale the clip limits too. Conversion to float PCM reverses the gain.
    int scale;

    Program(const GGUFModel & g, const fs::path & path, int t, int gain)
        : gf(g), blob(path), width(t), scale(gain) {}

    const float * raw(string key, size_t count) {
        key = "tok_dec.dec." + key;
        auto w = ggml_get_tensor(gf.meta,key.c_str());
        require(w && w->type == GGML_TYPE_F32 && size_t(ggml_nelements(w))==count,key.c_str());
        return static_cast<const float *>(gf_get_data(gf,key.c_str()));
    }
    string constant(int type, const Shape & dims, string value) {
        string name = "c_" + to_string(++serial);
        string val = bytes(2,tensorType(type,dims)) + value;
        block += bytes(3,bytes(1,"const")+bytes(3,named(name,type,dims))+entry(5,"val",val));
        return name;
    }
    string immediate(int type, const Shape & dims, string v) {
        return constant(type,dims,bytes(3,bytes(1,v)));
    }
    string ints(Shape list, bool scalar=false) {
        string data;
        for (int i : list) data += varint(i);
        return immediate(IntType,scalar ? Shape{} : Shape{int(list.size())},bytes(2,bytes(1,data)));
    }
    string scalar(Half x) {
        return immediate(HalfType,{},bytes(7,bytes(1,string((char*)&x,2))));
    }
    string weights(const Shape & dims, const vector<Half> & w) {
        if (w.size()==1) {
            return immediate(HalfType,dims,bytes(7,bytes(1,string((const char*)w.data(),2))));
        }
        return constant(HalfType,dims,bytes(5,bytes(1,"@model_path/weights/weight.bin")+number(2,blob.add(w))));
    }
    using Inputs = initializer_list<pair<string,string>>;
    string op(string kind, Inputs inputs, Shape dims) {
        string name = kind=="clip" ? "y" : kind+"_"+to_string(++serial);
        string body = bytes(1,kind);
        for (auto & kv : inputs) body += entry(2,kv.first,bytes(1,bytes(1,kv.second)));
        block += bytes(3,body+bytes(3,named(name,HalfType,dims)));
        return name;
    }
    string snake(string x, int c, string key) {
        auto a = raw(key+".alpha",c);
        auto b = raw(key+".beta",c);
        vector<Half> alpha(c), inv(c);
        for (int i=0;i<c;i++) {
            alpha[i] = Half(expf(a[i]));
            inv[i] = Half(1.f/(expf(b[i])+1e-9f));
        }
        Shape dims{1,c,1,width};
        auto z = op("mul",{{"x",x},{"y",weights({1,c,1,1},alpha)}},dims);
        z = op("sin",{{"x",z}},dims);
        z = op("mul",{{"x",z},{"y",z}},dims);
        z = op("mul",{{"x",z},{"y",weights({1,c,1,1},inv)}},dims);
        return op("add",{{"x",x},{"y",z}},dims);
    }
    string conv(string x, string key, int ic, int oc, int k, int dilation, int stride=1) {
        int channels = oc*stride;
        size_t n = size_t(channels)*ic*k;
        auto w = raw(key+".weight",n);
        auto b = raw(key+".bias",oc);
        vector<Half> kernel(n), bias(channels);
        if (stride==1) {
            float gain = key=="6.conv" ? float(scale) : 1.f;
            for (size_t i=0;i<n;i++) kernel[i]=Half(w[i]*gain);
            for (int i=0;i<oc;i++) bias[i]=Half(b[i]*gain);
        } else {
            // A causal two-tap filter per output phase. Interleave phases in time.
            for (int o=0;o<channels;o++) {
                bias[o]=Half(b[o/stride]);
                for (int i=0;i<ic;i++) {
                    auto src=w+(i*oc+o/stride)*2*stride+o%stride;
                    auto dst=kernel.data()+(o*ic+i)*2;
                    dst[0]=Half(src[stride]);
                    dst[1]=Half(src[0]);
                }
            }
        }
        int pad=(k-1)*dilation;
        auto y=op("conv",{{"x",x},{"weight",weights({channels,ic,1,k},kernel)},
            {"bias",weights({channels},bias)},{"strides",ints({1,1})},
            {"pad_type",immediate(StringType,{},bytes(4,bytes(1,pad?"custom":"valid")))},
            {"pad",ints({0,0,pad,0})},{"dilations",ints({1,dilation})},{"groups",ints({1},true)}},
            {1,channels,1,width});
        if (stride==1) return y;
        Shape first{1,oc,stride,width};
        y=op("reshape",{{"x",y},{"shape",ints(first)}},first);
        y=op("transpose",{{"x",y},{"perm",ints({0,1,3,2})}},{1,oc,width,stride});
        width*=stride;
        Shape out{1,oc,1,width};
        return op("reshape",{{"x",y},{"shape",ints(out)}},out);
    }
    string build() {
        Shape input{1,1024,1,width};
        string x=conv("x","0.conv",1024,1536,7,1);
        int ic=1536, stage=0;
        for (int stride : {8,5,4,3}) {
            string p=to_string(++stage);
            int oc=ic/2;
            x=snake(x,ic,p+".snake");
            x=conv(x,p+".conv_t",ic,oc,2,1,stride);
            int r=0;
            for (int dilation : {1,3,9}) {
                string key=p+".res."+to_string(r++);
                auto y=snake(x,oc,key+".act1");
                y=conv(y,key+".conv1",oc,oc,7,dilation);
                y=snake(y,oc,key+".act2");
                y=conv(y,key+".conv2",oc,oc,1,1);
                x=op("add",{{"x",x},{"y",y}},{1,oc,1,width});
            }
            ic=oc;
        }
        x=snake(x,96,"5.snake");
        x=conv(x,"6.conv",96,1,7,1);
        Shape output{1,1,1,width};
        op("clip",{{"x",x},{"alpha",scalar(-scale)},{"beta",scalar(scale)}},output);
        blob.finish();
        string fn=bytes(1,named("x",HalfType,input))+bytes(2,"CoreML6")+entry(3,"CoreML6",block);
        string desc=bytes(1,feature("x",input))+bytes(10,feature("y",output));
        return number(1,7)+bytes(2,desc)+bytes(502,number(1,1)+entry(2,"main",fn));
    }
};

void writeFile(fs::path p, const string & data) {
    ofstream f;
    f.exceptions(ios::badbit|ios::failbit);
    f.open(p,ios::binary);
    f.write(data.data(),data.size());
    f.close();
}
void package(const GGUFModel & gf, fs::path path, int width, int gain) {
    auto root=path/"Data/com.apple.CoreML";
    fs::create_directories(root/"weights");
    Program builder(gf,root/"weights/weight.bin",width,gain);
    writeFile(root/"model.mlmodel",builder.build());
    writeFile(path/"Manifest.json",R"({
      "fileFormatVersion":"1.0.0",
      "rootModelIdentifier":"3367E782-4642-42B4-BB74-2A62AFB6325C",
      "itemInfoEntries":{
        "3367E782-4642-42B4-BB74-2A62AFB6325C":{"author":"com.apple.CoreML","description":"CoreML Model Specification","name":"model.mlmodel","path":"com.apple.CoreML/model.mlmodel"},
        "B52398A8-DA56-4255-A30F-C9E5ABBC814F":{"author":"com.apple.CoreML","description":"CoreML Model Weights","name":"weights","path":"com.apple.CoreML/weights"}
      }
    })");
}

NSURL * url(const fs::path & p) {
    return [NSURL fileURLWithFileSystemRepresentation:p.c_str() isDirectory:YES relativeToURL:nil];
}
void checkML(id obj, NSError * e) {
    if (!obj) throw runtime_error(e ? e.description.UTF8String : "CoreML failure");
}

bool placement(NSURL * path, MLModelConfiguration * cfg, int width) {
    auto done=dispatch_semaphore_create(0);
    __block int ane=0, cpu=0, gpu=0, other=0;
    [MLComputePlan loadContentsOfURL:path configuration:cfg completionHandler:^(MLComputePlan * plan,NSError * err) {
        if (err) NSLog(@"DAC plan: %@",err);
        for (MLModelStructureProgramOperation * op in plan.modelStructure.program.functions[@"main"].block.operations) {
            auto device=[plan computeDeviceUsageForMLProgramOperation:op].preferredComputeDevice;
            if (!device) {
                if (![op.operatorName isEqualToString:@"const"]) ++other;
                continue;
            }
            if ([device isKindOfClass:MLNeuralEngineComputeDevice.class]) ++ane;
            else if ([device isKindOfClass:MLCPUComputeDevice.class]) ++cpu;
            else if ([device isKindOfClass:MLGPUComputeDevice.class]) ++gpu;
            else ++other;
        }
        dispatch_semaphore_signal(done);
    }];
    require(!dispatch_semaphore_wait(done,dispatch_time(DISPATCH_TIME_NOW,60LL*NSEC_PER_SEC)),"plan timeout");
    fprintf(stderr,"T_up=%d ANE=%d GPU=%d CPU=%d other=%d\n",width,ane,gpu,cpu,other);
    return ane==200 && !gpu && !cpu && !other;
}

struct TempDir {
    fs::path path;
    ~TempDir() { error_code ec; fs::remove_all(path,ec); }
};

struct Dac {
    MLModel * model=nil;
    MLMultiArray * input=nil;
    MLDictionaryFeatureProvider * provider=nil;
    int width=0, gain=1;

    void load(fs::path path, int t, int scale) {
        NSError * e=nil;
        auto cfg=[MLModelConfiguration new];
        cfg.computeUnits=MLComputeUnitsCPUAndNeuralEngine;
        require(placement(url(path),cfg,t),"placement rejected");
        model=[MLModel modelWithContentsOfURL:url(path) configuration:cfg error:&e];
        checkML(model,e);
        input=[[MLMultiArray alloc] initWithShape:@[@1,@1024,@1,@(t)] dataType:MLMultiArrayDataTypeFloat16 error:&e];
        checkML(input,e);
        provider=[[MLDictionaryFeatureProvider alloc] initWithDictionary:@{@"x":input} error:&e];
        checkML(provider,e);
        width=t;
        gain=scale;
    }

    void compile(const GGUFModel & gf, fs::path dir, int t, int scale) {
        TempDir pkg{dir/"build.mlpackage"};
        package(gf,pkg.path,t,scale);
        NSError * e=nil;
        NSURL * result=[MLModel compileModelAtURL:url(pkg.path) error:&e];
        checkML(result,e);
        TempDir compiled{result.path.fileSystemRepresentation};
        fs::remove_all(pkg.path);
        auto dest=dir/"dac.mlmodelc";
        fs::rename(compiled.path,dest);
        load(dest,t,scale);
    }

    void predict(const float * data, int pitch, int available, int left, float * out) {
        @autoreleasepool {
            auto dst=(Half*)input.dataPointer;
            int step=input.strides[1].intValue;
            require(dst && step>=width && input.strides.lastObject.intValue==1,"DAC input stride");
            for (int c=0;c<1024;c++) {
                auto row=dst+c*step;
                for (int i=0;i<available;i++) row[i]=Half(data[c*pitch+i]);
                fill(row+available,row+width,Half(0));
            }
            NSError * e=nil;
            id<MLFeatureProvider> res=[model predictionFromFeatures:provider error:&e];
            checkML(res,e);
            MLMultiArray * y=[res featureValueForName:@"y"].multiArrayValue;
            require(y && y.count==width*480 && y.dataType==MLMultiArrayDataTypeFloat16,"DAC output shape");
            auto ptr=(const Half*)y.dataPointer;
            int stride=y.strides.lastObject.intValue;
            require(ptr && stride>0,"DAC output stride");
            for (int i=left*480;i<available*480;i++) {
                float v=float(ptr[i*stride])/float(gain);
                if (!isfinite(v)) throw runtime_error("nonfinite DAC");
                out[i-left*480]=clamp(v,-1.f,1.f);
            }
        }
    }
};

struct Mapping {
    GGUFModel gf{};
    explicit Mapping(const char * path) { require(gf_load(&gf,path),"GGUF open"); }
    ~Mapping() { gf_close(&gf); }
};

#ifdef ANE_CODEC_TEST
} // namespace
void probe(const char * file) {
    Mapping m(file);
    constexpr int t=128;
    @autoreleasepool {
        try {
            TempDir temp{fs::temp_directory_path()/NSUUID.UUID.UUIDString.UTF8String};
            Dac dac;
            dac.compile(m.gf,temp.path,t,16);
            vector<float> x(1024*t), y(t*480);
            dac.predict(x.data(),t,t,0,y.data());
        } catch(const exception & ex) { fprintf(stderr,"probe %s\n",ex.what()); exit(2); }
    }
}
namespace {
#endif
} // namespace

namespace {
struct CpuPreDac {
    BackendPair bp{};
    QwenQuantizerDecoder qdec{};
    QwenTokenizerTransformer transformer{};
    QwenUpsampleStage upsample{};
    WeightCtx pre{}, half{};
    ggml_tensor * pre_conv_w=nullptr, * pre_conv_b=nullptr;
    GraphArena arena{};
    ggml_backend_sched_t sched=nullptr;
    mutex lock;
    vector<int32_t> positions;
    vector<float> attention;

    ~CpuPreDac() {
        if (sched) ggml_backend_sched_free(sched);
        graph_arena_free(&arena);
        wctx_free(&half);
        wctx_free(&pre);
        upsample_stage_free(&upsample);
        tok_trans_free(&transformer);
        quant_decoder_free(&qdec);
        backend_release(bp.backend,bp.cpu_backend);
    }

    void narrow(const GGUFModel & gf) {
        // Repack the two weight buffers so the old F32 projections can be freed.
        wctx_init(&half,128);
        auto keep=[&](ggml_tensor *& w) {
            if (!w) return;
            auto copy=ggml_dup_tensor(half.ctx,w);
            ggml_set_name(copy,ggml_get_name(w));
            half.pending.push_back({copy,w->data,ggml_nbytes(w),0});
            w=copy;
        };
        auto convert=[&](ggml_tensor *& w) {
            if (w->type==GGML_TYPE_F32) w=gf_load_conv(&half,gf,ggml_get_name(w));
            else keep(w);
        };
        keep(transformer.input_proj_b);
        keep(transformer.output_proj_b);
        keep(transformer.norm_w);
        convert(transformer.input_proj_w);
        convert(transformer.output_proj_w);
        for (int i=0;i<transformer.num_layers;i++) {
            auto & l=transformer.layers[i];
            keep(l.input_norm_w);
            keep(l.attn_scale);
            keep(l.post_attn_norm_w);
            keep(l.mlp_scale);
            convert(l.attn.q_proj_w);
            convert(l.attn.k_proj_w);
            convert(l.attn.v_proj_w);
            convert(l.attn.o_proj_w);
            convert(l.mlp.gate_proj_w);
            convert(l.mlp.up_proj_w);
            convert(l.mlp.down_proj_w);
        }
        for (int i=0;i<upsample.num_blocks;i++) {
            keep(upsample.transconv_w[i]);
            keep(upsample.transconv_b[i]);
            auto & block=upsample.convnext[i];
            keep(block.dwconv_w);
            keep(block.dwconv_b);
            keep(block.norm_w);
            keep(block.norm_b);
            keep(block.pwconv1_b);
            keep(block.pwconv2_b);
            keep(block.gamma);
            convert(upsample.convnext[i].pwconv1_w);
            convert(upsample.convnext[i].pwconv2_w);
        }
        require(wctx_alloc(&half,bp.backend),"F16 weights");
        upsample_stage_free(&upsample);
        tok_trans_free(&transformer);
    }
    void load(const GGUFModel & gf, int threads, bool fp16, bool halfConv=false) {
        bp=backend_init("CodecCPU","CPU");
        require(bp.backend && !bp.has_gpu,"CPU backend");
        ggml_backend_cpu_set_n_threads(bp.backend,threads);
        require(quant_decoder_load(&qdec,gf,bp.backend) && qdec.num_quantizers==16 && qdec.codebook_size==2048 &&
                tok_trans_load(&transformer,gf,bp.backend) && upsample_stage_load(&upsample,gf,bp.backend),"pre-DAC load");
        wctx_init(&pre,4);
        pre_conv_w=halfConv ? gf_load_conv(&pre,gf,"tok_dec.pre_conv.weight") : gf_load_tensor_f32(&pre,gf,"tok_dec.pre_conv.weight");
        pre_conv_b=gf_load_tensor(&pre,gf,"tok_dec.pre_conv.bias");
        require(wctx_alloc(&pre,bp.backend),"pre-conv weights");
        require(transformer.num_layers==8 && transformer.sliding_window==72 &&
                transformer.latent_dim==1024 && upsample.num_blocks==2 &&
                upsample.channels==1024 && upsample.upsample_ratio==2 &&
                pre_conv_w->ne[0]==3 && pre_conv_w->ne[1]==512 && pre_conv_w->ne[2]==1024,
                "unsupported tokenizer dimensions");
        if (fp16) narrow(gf);
        require(graph_arena_init(&arena,4096),"graph arena");
        sched=backend_sched_new(bp,4096);
        require(sched,"scheduler");
    }

    void chunk(const int32_t * src, int pitch, int T, int left, float * dst) {
        ggml_backend_sched_reset(sched);
        auto ctx=graph_arena_begin(&arena);
        auto codes=ggml_new_tensor_2d(ctx,GGML_TYPE_I32,T,16);
        auto pos=ggml_new_tensor_1d(ctx,GGML_TYPE_I32,T);
        auto mask=ggml_new_tensor_2d(ctx,GGML_TYPE_F32,T,T);
        ggml_set_input(codes);
        ggml_set_input(pos);
        ggml_set_input(mask);
        auto h=quant_decode(ctx,&qdec,codes);
        h=ggml_cont(ctx,ggml_transpose(ctx,h));
        if (pre_conv_w->type==GGML_TYPE_F32) {
            // Explicit F32 im2col keeps both operands at full precision.
            auto x=ggml_reshape_3d(ctx,h,T,512,1);
            auto cols=ggml_im2col(ctx,pre_conv_w,x,1,0,2,0,1,0,false,GGML_TYPE_F32);
            auto windows=ggml_view_2d(ctx,cols,1536,T,cols->nb[1],0);
            auto proj=ggml_mul_mat(ctx,ggml_reshape_2d(ctx,pre_conv_w,1536,1024),windows);
            h=ggml_cont(ctx,ggml_transpose(ctx,ggml_add(ctx,proj,pre_conv_b)));
        } else {
            h=qwen_causal_conv1d(ctx,pre_conv_w,pre_conv_b,h,3,1);
        }
        h=ggml_cont(ctx,ggml_transpose(ctx,h));
        h=tok_trans_forward(ctx,&transformer,h,pos,mask);
        h=ggml_cont(ctx,ggml_transpose(ctx,h));
        h=upsample_stage_forward(ctx,&upsample,h);
        ggml_set_output(h);
        auto graph=ggml_new_graph_custom(ctx,4096,false);
        ggml_build_forward_expand(graph,h);
        require(ggml_backend_sched_alloc_graph(sched,graph),"pre-DAC allocation");
        for (int k=0;k<16;k++) ggml_backend_tensor_set(codes,src+k*pitch,k*T*4,T*4);
        tok_trans_build_positions(T,positions);
        tok_trans_build_causal_sliding_mask(T,transformer.sliding_window,attention);
        ggml_backend_tensor_set(pos,positions.data(),0,T*4);
        ggml_backend_tensor_set(mask,attention.data(),0,T*T*4);
        require(ggml_backend_sched_graph_compute(sched,graph)==GGML_STATUS_SUCCESS,"CPU compute");
        int count=(T-left)*4;
        for (int c=0;c<1024;c++)
            ggml_backend_tensor_get(h,dst+c*pitch*4,(c*T+left)*4*sizeof(float),count*sizeof(float));
    }
    vector<float> run(const int32_t * codes, int frames) {
        lock_guard<mutex> guard(lock);
        vector<float> out(4096*frames);
        for (int pos=0;pos<frames;) {
            // Recompute the last two 72-frame attention windows on CPU.
            int left=pos ? 144 : 0;
            int n=min(512-left,frames-pos);
            chunk(codes+pos-left,frames,n+left,left,out.data()+4*pos);
            pos+=n;
        }
        return out;
    }
};
} // namespace

struct AneCodec {
    CpuPreDac cpu;
    Dac main, middle, tail;
    mutex dacMutex;

    vector<float> render(const vector<float> & features, int frames, bool small=true) {
        lock_guard<mutex> guard(dacMutex);
        vector<float> pcm(frames*1920);
        int pitch=frames*4;
        for (int pos=0;pos<pitch;) {
            // Discard the causal warmup only after the first window.
            int left=pos ? 16 : 0;
            int start=pos-left;
            const int remaining=pitch-start;
            auto & dac=small && tail.width>=remaining ? tail :
                        small && middle.width>=remaining ? middle : main;
            int n=min(dac.width,remaining);
            dac.predict(features.data()+start,pitch,n,left,pcm.data()+pos*480);
            pos+=n-left;
        }
        return pcm;
    }
};

namespace {
struct CacheLock {
    int fd;
    explicit CacheLock(const fs::path & root) : fd(open(root.c_str(),O_RDONLY|O_DIRECTORY)) {
        if (fd<0 || flock(fd,LOCK_EX)) {
            if (fd>=0) close(fd);
            throw runtime_error("DAC cache lock");
        }
    }
    ~CacheLock() { close(fd); }
};

// Core ML compiles each shape independently. On APFS share identical weight
// extents by cloning before publication. Different revisions keep separate files.
void cloneWeights(const fs::path & primary, const fs::path & built) {
    auto a=primary/"weights/weight.bin", b=built/"weights/weight.bin";
    ifstream x(a,ios::binary), y(b,ios::binary);
    if (!x || !y) return;
    vector<char> l(256*1024), r(l.size());
    do {
        x.read(l.data(),l.size());
        y.read(r.data(),r.size());
        if (x.gcount()!=y.gcount() || memcmp(l.data(),r.data(),x.gcount())) return;
    } while (x && y);
    if (!x.eof() || !y.eof() || x.bad() || y.bad()) return;
    auto tmp=built.parent_path()/"clone.bin";
    if (clonefile(a.c_str(),tmp.c_str(),0)==0) fs::rename(tmp,b);
}

void cached(Dac & dac, const GGUFModel & gf, const fs::path & root, int width, int gain, int primary=0) {
    struct stat st{};
    require(fstat(gf.fd,&st)==0,"stat GGUF");
    string key=to_string(st.st_size)+"-"+to_string(st.st_mtimespec.tv_sec)+"-"+
        to_string(st.st_mtimespec.tv_nsec)+"-"+to_string(st.st_ino)+"-"+to_string(gain);
    auto target=root/("dac_v1_t"+to_string(width)+".mlmodelc");
    ifstream stamp(target/"codec.version");
    string saved;
    if (stamp>>saved && saved==key) {
        try {
            dac.load(target,width,gain);
            return;
        } catch (const exception & ex) {
            fprintf(stderr,"DAC cache reload: %s\n",ex.what());
        }
    }
    TempDir stage{root/NSUUID.UUID.UUIDString.UTF8String};
    dac.compile(gf,stage.path,width,gain);
    auto built=stage.path/"dac.mlmodelc";
    if (primary) cloneWeights(root/("dac_v1_t"+to_string(primary)+".mlmodelc"),built);
    writeFile(built/"codec.version",key);
    if (fs::exists(target)) {
        require(renamex_np(built.c_str(),target.c_str(),RENAME_SWAP)==0,"swap DAC cache");
    } else fs::rename(built,target);
}

bool valid(const int32_t * codes, int k, int t) {
    return codes && k==16 && t>=1 && t<=2048 &&
        all_of(codes,codes+16*t,[](int32_t x){ return unsigned(x)<2048; });
}

template<class F> bool attempt(F && f) noexcept {
    @autoreleasepool {
        @try {
            try { f(); return true; }
            catch (const exception & ex) { fprintf(stderr,"ANE codec: %s\n",ex.what()); }
            catch (...) { fprintf(stderr,"ANE codec failure\n"); }
        } @catch(NSException * e) { NSLog(@"ANE codec: %@",e); }
    }
    return false;
}
} // namespace

AneCodec * ane_codec_init(const char * file,int threads) {
    if (!file || !*file || threads>128) return nullptr;
    unique_ptr<AneCodec> ac;
    if (!attempt([&] {
        Mapping m(file);
        ac=make_unique<AneCodec>();
        ac->cpu.load(m.gf,threads>0 ? threads : 6,true);
        auto root=fs::absolute(file).parent_path()/".ane_cache";
        fs::create_directories(root);
        CacheLock guard(root);
        // Use only shapes with complete ANE placement. A tail is optional.
        if (!attempt([&]{ cached(ac->main,m.gf,root,136,16); })) {
            ac->main=Dac{};
            cached(ac->main,m.gf,root,128,16);
        }
        if (!attempt([&]{ cached(ac->middle,m.gf,root,104,16,ac->main.width); })) ac->middle=Dac{};
        if (!attempt([&]{ cached(ac->tail,m.gf,root,72,16,ac->main.width); })) ac->tail=Dac{};
    })) return nullptr;
    return ac.release();
}
void ane_codec_free(AneCodec * ac) { delete ac; }

bool ane_codec_decode(AneCodec * ac,const int32_t * codes,int K,int T,vector<float> & pcm) {
    pcm.clear();
    if (!ac || !valid(codes,K,T)) return false;
    return attempt([&]{ pcm=ac->render(ac->cpu.run(codes,T),T); });
}

#ifdef ANE_CODEC_TEST
void compare(AneCodec * ac, const char * file, const int32_t * codes, int t,
             void (*score)(const vector<float>&), bool tails) {
    for (int mode : {0,1,2}) @autoreleasepool {
        CpuPreDac pre;
        Mapping m(file);
        bool fp16=mode!=0;
        pre.load(m.gf,4,fp16,mode==1);
        auto features=pre.run(codes,t);
        for (int threads : {4,5,6}) {
            ggml_backend_cpu_set_n_threads(pre.bp.backend,threads);
            auto begin=chrono::steady_clock::now();
            for (int i=0;i<5;i++) features=pre.run(codes,t);
            double ms=chrono::duration<double,milli>(chrono::steady_clock::now()-begin).count();
            printf("pre conv%d F%d %dT %.4f ms/frame\n",mode==1?16:32,fp16?16:32,threads,ms/(5*t));
        }
        score(ac->render(features,t));
        if (!tails || mode!=2) continue;
        TempDir temp{fs::temp_directory_path()/NSUUID.UUID.UUIDString.UTF8String};
        Dac alt;
        alt.compile(m.gf,temp.path,64,16);
        for (int n : {30,34,44,45,60,72,90,112}) {
            vector<float> sub(n*4096);
            for (int c=0;c<1024;c++) copy_n(features.data()+c*t*4,n*4,sub.data()+c*n*4);
            for (int tail : {0,1,2}) {
                if (tail==1) swap(ac->tail,alt);
                auto begin=chrono::steady_clock::now();
                for (int i=0;i<4;i++) ac->render(sub,n,tail);
                printf("T=%d tail=%d %.2f ms\n",n,tail,chrono::duration<double,milli>(chrono::steady_clock::now()-begin).count()/4);
                if (tail==1) swap(ac->tail,alt);
            }
        }
    }
}
#endif

struct AneCodecAsync {
    struct Job {
        int64_t id;
        int frames;
        vector<int32_t> codes;
        vector<float> features;
        bool ok=false;
    };
    AneCodec * ac;
    ane_codec_done_cb callback;
    void * user;
    int capacity;
    int outstanding=0;
    bool stopping=false, cpuDone=false;
    mutex gate;
    condition_variable submitted, prepared;
    list<Job> pending,ready;
    thread cpu,dac;
#ifdef ANE_CODEC_TEST
    double cpuSeconds=0,dacSeconds=0;
#endif

    // Splice transfers ownership without allocating another queue node.
    // Hold the shared gate only for state changes, never for inference or callbacks.
    void prepareLoop() {
        list<Job> local;
        unique_lock<mutex> guard(gate);
        for (;;) {
            submitted.wait(guard,[&]{ return stopping || !pending.empty(); });
            if (pending.empty()) break;
            local.splice(local.end(),pending,pending.begin());
            guard.unlock();
            auto & job=local.front();
#ifdef ANE_CODEC_TEST
            auto begin=chrono::steady_clock::now();
#endif
            job.ok=attempt([&]{ job.features=ac->cpu.run(job.codes.data(),job.frames); });
#ifdef ANE_CODEC_TEST
            cpuSeconds+=chrono::duration<double>(chrono::steady_clock::now()-begin).count();
#endif
            job.codes.clear();
            guard.lock();
            ready.splice(ready.end(),local);
            prepared.notify_one();
        }
        cpuDone=true;
        prepared.notify_one();
    }

    void renderLoop() {
        list<Job> local;
        unique_lock<mutex> guard(gate);
        for (;;) {
            prepared.wait(guard,[&]{ return cpuDone || !ready.empty(); });
            if (ready.empty()) return;
            local.splice(local.end(),ready,ready.begin());
            guard.unlock();
            auto & job=local.front();
            vector<float> pcm;
#ifdef ANE_CODEC_TEST
            auto begin=chrono::steady_clock::now();
#endif
            bool ok=job.ok && attempt([&]{ pcm=ac->render(job.features,job.frames); });
#ifdef ANE_CODEC_TEST
            dacSeconds+=chrono::duration<double>(chrono::steady_clock::now()-begin).count();
#endif
            attempt([&]{ callback(job.id,std::move(pcm),ok,user); });
            local.clear();
            guard.lock();
            --outstanding;
        }
    }

    ~AneCodecAsync() {
        {
            lock_guard<mutex> guard(gate);
            stopping=true;
        }
        submitted.notify_one();
        if (cpu.joinable()) cpu.join();
        if (dac.joinable()) dac.join();
#ifdef ANE_CODEC_TEST
        printf("worker CPU %.2f ms DAC %.2f ms\n",cpuSeconds*1000,dacSeconds*1000);
#endif
    }
};

AneCodecAsync * ane_codec_async_start(AneCodec * ac,ane_codec_done_cb cb,void * user,int limit) {
    if (!ac || !cb) return nullptr;
    unique_ptr<AneCodecAsync> q;
    if (!attempt([&] {
        q=make_unique<AneCodecAsync>();
        q->ac=ac;
        q->callback=cb;
        q->user=user;
        q->capacity=limit>0 ? limit : 4;
        q->cpu=thread(&AneCodecAsync::prepareLoop,q.get());
        q->dac=thread(&AneCodecAsync::renderLoop,q.get());
    })) return nullptr;
    return q.release();
}
bool ane_codec_async_submit(AneCodecAsync * q,int64_t job_id,vector<int32_t> && codes,int K,int T) {
    if (!q || K!=16 || T<1 || T>2048 || codes.size()!=size_t(16*T) || !valid(codes.data(),K,T)) return false;
    try {
        lock_guard<mutex> guard(q->gate);
        if (q->stopping || q->outstanding>=q->capacity) return false;
        auto & job=q->pending.emplace_back();
        job.id=job_id;
        job.frames=T;
        job.codes=std::move(codes);
        ++q->outstanding;
        q->submitted.notify_one();
        return true;
    } catch (...) { return false; }
}
void ane_codec_async_finish(AneCodecAsync * q) { delete q; }
