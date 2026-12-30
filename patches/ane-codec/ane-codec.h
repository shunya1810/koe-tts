#pragma once
#include <cstdint>
#include <vector>

struct AneCodec;
struct AneCodecAsync;

// The engine must outlive all calls and async workers. Finish workers before free.
AneCodec * ane_codec_init(const char * codec_gguf_path, int cpu_threads = 0);
void ane_codec_free(AneCodec * ac);

// Contiguous [16,T], 1 <= T <= 2048. Failure clears out_pcm.
bool ane_codec_decode(AneCodec * ac, const int32_t * codes_kt, int K, int T, std::vector<float> & out_pcm);

using ane_codec_done_cb = void (*)(int64_t job_id, std::vector<float> && pcm, bool ok, void * user_data);
// FIFO callbacks run on the DAC worker. max_queue bounds outstanding jobs (default 4).
AneCodecAsync * ane_codec_async_start(AneCodec * ac, ane_codec_done_cb cb, void * user_data, int max_queue);
// Nonblocking. On rejection (including full queue), the caller retains the codes.
bool ane_codec_async_submit(AneCodecAsync * q, int64_t job_id, std::vector<int32_t> && codes_kt, int K, int T);
// Stop producers first. Drains, joins and destroys q. Call once outside callbacks.
void ane_codec_async_finish(AneCodecAsync * q);
