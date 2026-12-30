#include "bpe.h"
#include <iostream>
int main(int argc, char** argv) {
    BPETokenizer tok{};
    if (argc != 2 || !load_bpe_from_gguf(&tok,argv[1])) return 1;
    const char* keys[] = {"qwen3-tts.text.im_start_id", "qwen3-tts.text.im_end_id",
        "qwen3-tts.text.tts_pad_id", "qwen3-tts.text.tts_bos_id", "qwen3-tts.text.tts_eos_id"};
    if (!bpe_load_specials_from_keys(&tok,argv[1],keys,5)) return 2;
    std::string line;
    while (std::getline(std::cin,line)) {
        for (int token: bpe_encode(&tok,"<|im_start|>assistant\n"+line+
            "<|im_end|>\n<|im_start|>assistant\n",false))
            std::cout << token << " ";
        std::cout << "\n";
    }
}
