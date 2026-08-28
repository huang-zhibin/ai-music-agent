import importlib.util
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "essentia_analyze.py"
SPEC = importlib.util.spec_from_file_location("essentia_analyze", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(MODULE)


class EssentiaAnalyzeHelpersTest(unittest.TestCase):
    def test_mean_scores_averages_frames_and_sorts_descending(self):
        scores = MODULE._mean_scores(
            [[0.1, 0.8, 0.2], [0.3, 0.4, 0.6]],
            ["first", "second", "third"],
        )
        self.assertEqual([item[0] for item in scores], ["second", "third", "first"])
        self.assertAlmostEqual(scores[0][1], 0.6)
        self.assertAlmostEqual(scores[1][1], 0.4)
        self.assertAlmostEqual(scores[2][1], 0.2)

    def test_mean_scores_rejects_wrong_output_dimension(self):
        with self.assertRaisesRegex(ValueError, "输出维度"):
            MODULE._mean_scores([[0.1]], ["first", "second"])

    def test_prediction_output_uses_prediction_node(self):
        output = MODULE._prediction_output(
            {
                "schema": {
                    "outputs": [
                        {"name": "logits", "output_purpose": ""},
                        {"name": "scores", "output_purpose": "predictions"},
                    ]
                }
            }
        )
        self.assertEqual(output, "scores")


if __name__ == "__main__":
    unittest.main()
