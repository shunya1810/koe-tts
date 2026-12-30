#include "qwen.h"
#include <algorithm>
#include <atomic>
#include <chrono>
#include <cmath>
#include <condition_variable>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <iostream>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

using Clock = std::chrono::steady_clock;

struct Output {
    Clock::time_point start;
    bool live = false;
    bool framed = false;
    double first = -1, ready = -1, gap = 0;
    size_t streamed = 0;
    std::vector<float> samples;
    double elapsed() const {
        return std::chrono::duration<double>(Clock::now() - start).count();
    }
    static bool receive(const float* pcm, int count, void* ptr) {
        auto& out = *static_cast<Output*>(ptr);
        if (count <= 0) return true;
        double t = out.elapsed();
        if (out.framed) {
            uint32_t nbytes = static_cast<uint32_t>(count) * sizeof(float);
            out.streamed += static_cast<size_t>(count);
            return fwrite(&nbytes, sizeof(nbytes), 1, stdout) == 1 &&
                   fwrite(pcm, sizeof(float), count, stdout) == size_t(count) &&
                   fflush(stdout) == 0;
        }
        if (out.live) {
            out.streamed += static_cast<size_t>(count);
            return fwrite(pcm, sizeof(float), count, stdout) == size_t(count) &&
                   fflush(stdout) == 0;
        }
        if (out.samples.empty()) out.first = t;
        out.gap = std::max(out.gap, t - out.first - out.samples.size() / 24000.0);
        out.samples.insert(out.samples.end(), pcm, pcm + count);
        if (out.ready < 0 && out.samples.size() >= 4800) out.ready = t;
        return true;
    }
};

static bool fill_tts_params(qt_tts_params* p, const char* text, int fixed_frames) {
    qt_tts_default_params(p);
    p->text = text;
    p->speaker = "ref_audio";
    p->lang = "auto";
    p->seed = 42;
    p->max_new_tokens = fixed_frames > 0 ? fixed_frames : 2048;
    p->temperature = p->subtalker_temperature = 0.9f;
    p->top_k = p->subtalker_top_k = 50;
    p->top_p = p->subtalker_top_p = 1.0f;
    p->repetition_penalty = 1.05f;
    p->dump_dir = std::getenv("BLOOD_DUMP");
    return true;
}

static bool write_all(const void* data, size_t nbytes) {
    return nbytes == 0 || fwrite(data, 1, nbytes, stdout) == nbytes;
}

static int run_batch(qt_context* ctx, double chunk, int max_batch, bool s16, int fixed_frames) {
    struct Job {
        int64_t id;
        std::string text;
    };

    std::mutex q_mtx;
    std::condition_variable q_cv;
    std::condition_variable q_space_cv;
    std::deque<Job> queue;
    bool eof = false;
    std::atomic<bool> failed{false};
    std::mutex out_mtx;

    const size_t max_queued = static_cast<size_t>(max_batch) * 2;
    std::vector<std::thread> workers;
    workers.reserve(static_cast<size_t>(max_batch + 16));

    for (int t = 0; t < max_batch + 16; ++t) {
        workers.emplace_back([&]() {
            std::vector<int16_t> pcm16;
            for (;;) {
                Job job;
                {
                    std::unique_lock<std::mutex> lk(q_mtx);
                    q_cv.wait(lk, [&]() { return !queue.empty() || eof || failed.load(); });
                    if (failed.load() || (queue.empty() && eof)) break;
                    job = std::move(queue.front());
                    queue.pop_front();
                    q_space_cv.notify_one();
                }

                qt_tts_params p;
                fill_tts_params(&p, job.text.c_str(), fixed_frames);
                Output out;
                if (chunk > 0) {
                    p.on_chunk = Output::receive;
                    p.on_chunk_user_data = &out;
                }
                qt_audio audio{};
                if (qt_synthesize(ctx, &p, &audio) != QT_STATUS_OK) {
                    std::cerr << qt_last_error();
                    failed.store(true);
                    q_cv.notify_all();
                    q_space_cv.notify_all();
                    break;
                }
                const float* samples = nullptr;
                size_t n_samples = 0;
                if (chunk > 0) {
                    samples = out.samples.data();
                    n_samples = out.samples.size();
                } else {
                    samples = audio.samples;
                    n_samples = static_cast<size_t>(audio.n_samples);
                }
                if (n_samples == 0 || !samples) {
                    qt_audio_free(&audio);
                    failed.store(true);
                    q_cv.notify_all();
                    q_space_cv.notify_all();
                    break;
                }

                if (s16) {
                    pcm16.resize(n_samples);
                    for (size_t i = 0; i < n_samples; ++i) {
                        long v = std::lrintf(samples[i] * 32768.0f);
                        if (v < -32768) v = -32768;
                        if (v > 32767) v = 32767;
                        pcm16[i] = static_cast<int16_t>(v);
                    }
                }

                bool ok = false;
                {
                    std::lock_guard<std::mutex> lk(out_mtx);
                    if (!failed.load()) {
                        ok = std::fprintf(stdout, "%lld %zu\n", static_cast<long long>(job.id), n_samples) > 0;
                        if (ok) {
                            if (s16) {
                                ok = write_all(pcm16.data(), n_samples * sizeof(int16_t));
                            } else {
                                ok = write_all(samples, n_samples * sizeof(float));
                            }
                        }
                        if (ok) ok = (fflush(stdout) == 0);
                    }
                }
                qt_audio_free(&audio);
                if (!ok) {
                    failed.store(true);
                    q_cv.notify_all();
                    q_space_cv.notify_all();
                    break;
                }
            }
        });
    }

    std::string line;
    while (!failed.load() && std::getline(std::cin, line)) {
        const size_t tab = line.find('\t');
        if (tab == std::string::npos) {
            failed.store(true);
            break;
        }
        int64_t id = -1;
        try {
            id = std::stoll(line.substr(0, tab));
        } catch (...) {
            failed.store(true);
            break;
        }
        std::string text = line.substr(tab + 1);
        if (id < 0 || text.empty()) {
            failed.store(true);
            break;
        }
        std::unique_lock<std::mutex> lk(q_mtx);
        q_space_cv.wait(lk, [&]() { return queue.size() < max_queued || failed.load(); });
        if (failed.load()) break;
        queue.push_back(Job{id, std::move(text)});
        q_cv.notify_one();
    }

    {
        std::lock_guard<std::mutex> lk(q_mtx);
        eof = true;
    }
    q_cv.notify_all();
    for (auto& w : workers) w.join();
    return failed.load() ? 1 : 0;
}

int main(int argc, char** argv) {
    for (auto key : {"DUMP","FRAMES","ANE_CODEC","ANE_CPU_THREADS","ANE_KEEP_METAL_CODEC",
                     "AR_PROFILE","KV_TYPE","MAX_SEQ_LEN","PREFILL_MIN_BATCH","SERIAL_PREFILL","VERIFY_PREFILL","NSG"}) {
        if (auto value = std::getenv((std::string("KOE_") + key).c_str()))
            setenv((std::string("BLOOD_") + key).c_str(), value, 1);
    }
    bool live = false;
    bool framed = false;
    bool s16 = false;
    int batch = 0;

    if (argc < 4) {
        std::cerr << "Usage: koe-tts-engine TALKER CODEC CHUNK_SECONDS [--pcm|--pcm-framed|--batch N [--s16]] < text.txt\n";
        return 2;
    }
    for (int i = 4; i < argc; ++i) {
        if (!std::strcmp(argv[i], "--pcm")) {
            live = true;
        } else if (!std::strcmp(argv[i], "--pcm-framed")) {
            framed = true;
        } else if (!std::strcmp(argv[i], "--s16")) {
            s16 = true;
        } else if (!std::strcmp(argv[i], "--batch") && i + 1 < argc) {
            batch = std::atoi(argv[++i]);
            if (batch < 1 || batch > 128) return 2;
        } else {
            return 2;
        }
    }
    if ((live && (framed || batch > 0 || s16)) || (framed && (batch > 0 || s16)) || (s16 && batch == 0)) {
        return 2;
    }

    int fixed_frames = 0;
    if (const char* fixed = std::getenv("BLOOD_FRAMES")) {
        fixed_frames = std::atoi(fixed);
        if (fixed_frames < 1 || fixed_frames > 2048) return 2;
    }

    qt_init_params init;
    qt_init_default_params(&init);
    init.talker_path = argv[1];
    init.codec_path = argv[2];
    const double chunk = std::stod(argv[3]);
    if (!std::isfinite(chunk) || chunk < 0 || chunk > 24 || ((live || framed) && !chunk)) return 2;
    if (chunk > 0) init.codec_chunk_sec = static_cast<float>(chunk);
#ifdef __APPLE__
    if (batch > 0 && chunk == 0 && !std::getenv("BLOOD_ANE_CODEC")) {
        setenv("BLOOD_ANE_CODEC", "1", 0);
    }
#endif
    if (batch > 1) init.max_batch = batch;

    auto start = Clock::now();
    auto* ctx = qt_init(&init);
    if (!ctx) {
        std::cerr << qt_last_error();
        return 1;
    }
    const double load_s = std::chrono::duration<double>(Clock::now() - start).count();

    if (batch > 0) {
        std::fprintf(stdout, "%.6f\n", load_s);
        std::fflush(stdout);
        int rc = run_batch(ctx, chunk, batch, s16, fixed_frames);
        qt_free(ctx);
        return rc;
    }

    if (framed) {
        std::fprintf(stdout, "%.6f\n", load_s);
        std::fflush(stdout);
        std::string line;
        while (std::getline(std::cin, line)) {
            qt_tts_params p;
            fill_tts_params(&p, line.c_str(), fixed_frames);
            Output out;
            out.framed = true;
            p.on_chunk = Output::receive;
            p.on_chunk_user_data = &out;
            qt_audio audio{};
            out.start = Clock::now();
            if (qt_synthesize(ctx, &p, &audio) != QT_STATUS_OK) {
                std::cerr << qt_last_error();
                qt_free(ctx);
                return 1;
            }
            qt_audio_free(&audio);
            if (out.streamed == 0) {
                qt_free(ctx);
                return 3;
            }
            uint32_t sentinel = 0;
            if (fwrite(&sentinel, sizeof(sentinel), 1, stdout) != 1 || fflush(stdout) != 0) {
                qt_free(ctx);
                return 1;
            }
        }
        qt_free(ctx);
        return 0;
    }

    if (!live) std::cout << load_s << std::endl;
    std::string line;
    while (std::getline(std::cin, line)) {
        qt_tts_params p;
        fill_tts_params(&p, line.c_str(), fixed_frames);
        Output out;
        out.live = live;
        if (chunk > 0) {
            p.on_chunk = Output::receive;
            p.on_chunk_user_data = &out;
        }
        qt_audio audio{};
        out.start = Clock::now();
        if (qt_synthesize(ctx, &p, &audio) != QT_STATUS_OK) {
            std::cerr << qt_last_error();
            return 1;
        }
        double seconds = out.elapsed();
        if (chunk == 0) Output::receive(audio.samples, audio.n_samples, &out);
        qt_audio_free(&audio);
        if (live) continue;
        if (out.samples.empty()) return 3;
        std::cout << seconds << " " << out.first << " " << out.ready << " "
                  << out.gap << " " << out.samples.size() << std::endl;
        std::cout.write(reinterpret_cast<char*>(out.samples.data()), out.samples.size() * sizeof(float)).flush();
    }
    qt_free(ctx);
}