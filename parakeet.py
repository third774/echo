import base64
import json
from pathlib import Path
import subprocess
import sys


class Parakeet:
    def __init__(self, folder, names):
        import onnxruntime as ort
        def load(file, threads):
            options = ort.SessionOptions()
            options.intra_op_num_threads = threads
            return ort.InferenceSession(str(folder / file), options, providers=["CPUExecutionProvider"])
        self.features = load("nemo128.onnx", 4)
        self.encoder = load("encoder-model.int8.onnx", 4)
        self.decoder = load("decoder_joint-model.int8.onnx", 1)
        self.tokens = [line.rsplit(" ", 1)[0] for line in (folder / "vocab.txt").read_text().splitlines()]
        if len(self.tokens) != 8193 or self.tokens[-1] != "<blk>":
            raise ValueError("Expected Parakeet TDT v3 vocabulary")
        self.ids = {piece: i for i, piece in enumerate(self.tokens)}
        self.set_names(names)

    def set_names(self, names):
        # Match all possible subword splits, not just a single tokenization.
        bias = {}
        for name in names:
            word = "▁" + name.replace(" ", "▁")
            for pos in range(len(word)):
                for end in range(pos + 1, len(word) + 1):
                    token = self.ids.get(word[pos:end])
                    if token is not None:
                        bias.setdefault(word[:pos], set()).add(token)
        self.bias = bias

    def transcribe(self, audio):
        import numpy as np
        pcm = subprocess.run(["ffmpeg", "-v", "error", "-protocol_whitelist", "pipe", "-i", "pipe:0",
                              "-t", "400", "-ac", "1", "-ar", "16000", "-f", "f32le", "pipe:1"],
                             input=audio, capture_output=True, check=True, timeout=20).stdout
        wave = np.frombuffer(pcm, dtype="<f4")
        if not 0 < wave.size < 6400000:
            raise ValueError("Empty or oversized recording")
        features, size = self.features.run(None, {"waveforms": wave[None], "waveforms_lens": np.array([wave.size])})
        frames, lengths = self.encoder.run(None, {"audio_signal": features, "length": size})
        blank = last = len(self.tokens) - 1
        state = [np.zeros((2, 1, 640), np.float32)] * 2
        text = ""
        t = repeats = self.boosted = 0
        while t < lengths[0]:
            logits, _, h, c = self.decoder.run(None, {
                "encoder_outputs": frames[:, :, t:t+1], "targets": np.array([[last]], np.int32),
                "target_length": np.ones(1, np.int32), "input_states_1": state[0], "input_states_2": state[1]})
            scores = logits.reshape(-1)
            for prefix, ids in self.bias.items():
                if text.endswith(prefix):
                    scores[list(ids)] += 2.5 if prefix else 1.0
            token = int(scores[:blank+1].argmax())
            advance = int(scores[blank+1:].argmax())
            if token != blank:
                self.boosted += int(token in self.bias.get("", ()))
                text += self.tokens[token]
                last, state = token, [h, c]
                repeats += 1
            if advance or token == blank or repeats >= 10:
                t += max(1, advance)
                repeats = 0
        return text.replace("▁", " ").strip()


if __name__ == "__main__":
    model = Parakeet(Path(sys.argv[1]), json.loads(sys.stdin.buffer.readline()))
    print("ready", flush=True)
    for line in sys.stdin.buffer:
        if line.startswith(b"["):
            model.set_names(json.loads(line))
            print("ready", flush=True)
            continue
        try:
            result = model.transcribe(base64.b64decode(line))
        except (ValueError, subprocess.SubprocessError):
            result = None
        print(json.dumps(result), flush=True)