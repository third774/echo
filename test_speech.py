import os
import unittest
from pathlib import Path
import parakeet as speech


class Speech(unittest.TestCase):
    @unittest.skipUnless(os.getenv("ECHO_SAMPLE"), "needs local audio and model")
    def test_recording(self):
        model = speech.Parakeet(Path(os.environ["ECHO_MODEL"]), os.environ["ECHO_NAMES"].split(","))
        text = model.transcribe(Path(os.environ["ECHO_SAMPLE"]).read_bytes())
        self.assertIn(os.environ["ECHO_EXPECT"], text)
        self.assertGreater(model.boosted, 0)
        encoder = model.encoder
        model.set_names([])
        self.assertFalse(model.bias)
        model.set_names([os.environ["ECHO_EXPECT"]])
        self.assertTrue(model.bias[""])
        self.assertIs(model.encoder, encoder)
        self.assertIn(os.environ["ECHO_EXPECT"], model.transcribe(Path(os.environ["ECHO_SAMPLE"]).read_bytes()))
