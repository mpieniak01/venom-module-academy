"""Edge cases for Academy dataset collection and training log parsing."""

import json
from unittest.mock import MagicMock

import pytest


class TestTrainingMetricsParserGaps:
    """Cover remaining branches in training_metrics_parser.py."""

    def setup_method(self):
        from venom_module_academy.services.academy.training_metrics_parser import TrainingMetricsParser

        self.parser = TrainingMetricsParser()

    def test_extract_epoch_continue_on_index_error(self, monkeypatch):
        """_extract_epoch continues past a bad match (only 1 group) and returns None."""
        import re

        fake_match = MagicMock()
        # group(1) OK, group(2) raises IndexError → continue
        fake_match.group = MagicMock(side_effect=[1, IndexError("no group")])
        monkeypatch.setattr(
            re, "search", MagicMock(side_effect=[fake_match, None, None, None])
        )
        result = self.parser._extract_epoch("Epoch 1/3")
        assert result is None

    def test_extract_loss_continue_on_value_error(self, monkeypatch):
        """_extract_loss continues past a match that raises ValueError and returns None."""
        import re

        fake_match = MagicMock()
        fake_match.group = MagicMock(side_effect=[ValueError("bad")])
        monkeypatch.setattr(
            re, "search", MagicMock(side_effect=[fake_match, None, None])
        )
        result = self.parser._extract_loss("Loss: ???")
        assert result is None

    def test_extract_learning_rate_continue_on_value_error(self, monkeypatch):
        """_extract_learning_rate handles ValueError and returns None."""
        import re

        fake_match = MagicMock()
        fake_match.group = MagicMock(side_effect=[ValueError("bad")])
        monkeypatch.setattr(re, "search", MagicMock(side_effect=[fake_match, None]))
        result = self.parser._extract_learning_rate("lr: ???")
        assert result is None

    def test_extract_accuracy_continue_on_value_error(self, monkeypatch):
        """_extract_accuracy handles ValueError and returns None."""
        import re

        fake_match = MagicMock()
        fake_match.group = MagicMock(side_effect=[ValueError("bad")])
        monkeypatch.setattr(re, "search", MagicMock(side_effect=[fake_match, None]))
        result = self.parser._extract_accuracy("acc: ???")
        assert result is None

    def test_extract_step_continue_on_index_error(self, monkeypatch):
        """_extract_step handles IndexError on second group and returns None."""
        import re

        fake_match = MagicMock()
        fake_match.group = MagicMock(side_effect=[100, IndexError("no group 2")])
        monkeypatch.setattr(re, "search", MagicMock(side_effect=[fake_match, None]))
        result = self.parser._extract_step("Step 100")
        assert result is None

    def test_aggregate_metrics_with_all_fields(self):
        """aggregate_metrics covers total_epochs, learning_rate, accuracy branches."""
        from venom_module_academy.services.academy.training_metrics_parser import TrainingMetrics

        m1 = TrainingMetrics(
            epoch=1,
            total_epochs=5,
            loss=0.5,
            learning_rate=1e-4,
            accuracy=0.8,
            progress_percent=20.0,
        )
        m2 = TrainingMetrics(
            epoch=2,
            total_epochs=5,
            loss=0.4,
            learning_rate=9e-5,
            accuracy=0.85,
            progress_percent=40.0,
        )
        result = self.parser.aggregate_metrics([m1, m2])
        assert result["total_epochs"] == 5
        assert result["learning_rate"] == pytest.approx(9e-5)
        assert result["accuracy"] == pytest.approx(0.85)
        assert result["min_loss"] == pytest.approx(0.4)
        assert result["avg_loss"] == pytest.approx(0.45)
        assert result["progress_percent"] == pytest.approx(40.0)
        assert len(result["loss_history"]) == 2

    def test_aggregate_metrics_no_loss_values(self):
        """aggregate_metrics with no loss values — no min/avg/history keys."""
        from venom_module_academy.services.academy.training_metrics_parser import TrainingMetrics

        m = TrainingMetrics(epoch=1, total_epochs=3)
        result = self.parser.aggregate_metrics([m])
        assert "min_loss" not in result
        assert result["current_epoch"] == 1


class TestDatasetCuratorGaps:
    """Cover remaining branches in dataset_curator.py."""

    def _make_curator(self, tmpdir, **kwargs):
        from venom_module_academy.services.academy.dataset_curator import DatasetCurator

        return DatasetCurator(output_dir=str(tmpdir), **kwargs)

    def test_training_example_bytes_output(self):
        """TrainingExample decodes bytes output correctly."""
        from venom_module_academy.services.academy.dataset_curator import TrainingExample

        ex = TrainingExample("inst", "input text", b"output bytes")
        assert ex.output == "output bytes"

    def test_collect_from_lessons_no_store(self, tmp_path):
        """collect_from_lessons returns 0 when lessons_store is None."""
        curator = self._make_curator(tmp_path)
        assert curator.collect_from_lessons() == 0

    def test_collect_from_lessons_with_success(self, tmp_path):
        """collect_from_lessons collects successful lessons."""
        mock_lesson = MagicMock()
        mock_lesson.result = "✅ sukces"
        mock_lesson.situation = "some situation"
        mock_lesson.action = "some action"
        mock_lesson.feedback = "lesson learned"
        mock_lesson.lesson_id = "lesson-1"
        mock_lesson.timestamp = "2024-01-01T00:00:00"
        mock_lesson.tags = []
        mock_lesson.metadata = {}

        mock_store = MagicMock()
        mock_store.get_all_lessons = MagicMock(return_value=[mock_lesson])

        curator = self._make_curator(tmp_path, lessons_store=mock_store)
        count = curator.collect_from_lessons()
        assert count == 1
        assert len(curator.examples) == 1

    def test_collect_from_lessons_skips_failure(self, tmp_path):
        """collect_from_lessons skips lessons without success marker."""
        mock_lesson = MagicMock()
        mock_lesson.result = "Failed"
        mock_lesson.situation = "situation"
        mock_lesson.action = "action"
        mock_lesson.feedback = "feedback"
        mock_lesson.tags = []
        mock_lesson.metadata = {}

        mock_store = MagicMock()
        mock_store.get_all_lessons = MagicMock(return_value=[mock_lesson])

        curator = self._make_curator(tmp_path, lessons_store=mock_store)
        count = curator.collect_from_lessons()
        assert count == 0

    def test_collect_from_lessons_with_tags(self, tmp_path):
        """collect_from_lessons calls get_lessons_by_tags when tags provided."""
        mock_store = MagicMock()
        mock_store.get_lessons_by_tags = MagicMock(return_value=[])

        curator = self._make_curator(tmp_path, lessons_store=mock_store)
        count = curator.collect_from_lessons(tags=["python"])
        assert count == 0
        mock_store.get_lessons_by_tags.assert_called_once_with(["python"])

    def test_collect_from_lessons_exception(self, tmp_path):
        """collect_from_lessons handles exceptions gracefully."""
        mock_store = MagicMock()
        mock_store.get_all_lessons = MagicMock(side_effect=RuntimeError("crash"))

        curator = self._make_curator(tmp_path, lessons_store=mock_store)
        assert curator.collect_from_lessons() == 0

    def test_collect_from_git_history_no_skill(self, tmp_path):
        """collect_from_git_history returns 0 when git_skill is None."""
        curator = self._make_curator(tmp_path)
        assert curator.collect_from_git_history() == 0

    def test_collect_from_task_history_no_manager(self, tmp_path):
        """collect_from_task_history returns 0 when state_manager is None."""
        curator = self._make_curator(tmp_path)
        assert curator.collect_from_task_history() == 0

    def test_collect_from_task_history_with_completed_tasks(self, tmp_path):
        """collect_from_task_history collects completed tasks."""
        mock_task = MagicMock()
        mock_task.status = "completed"
        mock_task.result = "This is a sufficiently long result text"
        mock_task.request = "User request text"
        mock_task.task_id = "task-1"
        mock_task.assigned_agent = "coder"
        mock_task.created_at = None

        mock_manager = MagicMock()
        mock_manager.get_all_tasks = MagicMock(return_value=[mock_task])

        curator = self._make_curator(tmp_path, state_manager=mock_manager)
        count = curator.collect_from_task_history()
        assert count == 1

    def test_collect_from_task_history_skips_incomplete(self, tmp_path):
        """collect_from_task_history skips non-completed when only_completed=True."""
        mock_task = MagicMock()
        mock_task.status = "pending"
        mock_task.result = "result text here for length"
        mock_task.request = "request"

        mock_manager = MagicMock()
        mock_manager.get_all_tasks = MagicMock(return_value=[mock_task])

        curator = self._make_curator(tmp_path, state_manager=mock_manager)
        assert curator.collect_from_task_history(only_completed=True) == 0

    def test_collect_from_task_history_skips_short_result(self, tmp_path):
        """collect_from_task_history skips tasks with very short results."""
        mock_task = MagicMock()
        mock_task.status = "completed"
        mock_task.result = "short"
        mock_task.request = "request"

        mock_manager = MagicMock()
        mock_manager.get_all_tasks = MagicMock(return_value=[mock_task])

        curator = self._make_curator(tmp_path, state_manager=mock_manager)
        assert curator.collect_from_task_history() == 0

    def test_collect_from_task_history_exception(self, tmp_path):
        """collect_from_task_history handles exceptions gracefully."""
        mock_manager = MagicMock()
        mock_manager.get_all_tasks = MagicMock(side_effect=RuntimeError("crash"))

        curator = self._make_curator(tmp_path, state_manager=mock_manager)
        assert curator.collect_from_task_history() == 0

    def test_save_dataset_sharegpt_format(self, tmp_path):
        """save_dataset writes valid ShareGPT JSONL."""
        from venom_module_academy.services.academy.dataset_curator import TrainingExample

        curator = self._make_curator(tmp_path)
        curator.examples = [
            TrainingExample("inst", "input text long enough", "output text long enough")
        ]
        path = curator.save_dataset(filename="test.jsonl", format="sharegpt")
        assert path.exists()
        with open(path, "r") as f:
            data = json.loads(f.readline())
        assert "conversations" in data

    def test_save_dataset_empty_raises(self, tmp_path):
        """save_dataset raises ValueError when no examples collected."""
        curator = self._make_curator(tmp_path)
        with pytest.raises(ValueError, match="Brak przykładów"):
            curator.save_dataset()

    def test_save_dataset_invalid_format_raises(self, tmp_path):
        """save_dataset raises ValueError for unknown format."""
        from venom_module_academy.services.academy.dataset_curator import TrainingExample

        curator = self._make_curator(tmp_path)
        curator.examples = [
            TrainingExample("i", "input long enough text", "output text")
        ]
        with pytest.raises(ValueError, match="Nieznany format"):
            curator.save_dataset(format="unknown")  # type: ignore[arg-type]  # intentionally invalid value to test the guard

    def test_get_statistics_with_examples(self, tmp_path):
        """get_statistics includes source breakdown and length averages."""
        from venom_module_academy.services.academy.dataset_curator import TrainingExample

        curator = self._make_curator(tmp_path)
        ex = TrainingExample("inst", "some input text here", "some output text")
        ex.metadata = {"source": "lessons_store"}
        curator.examples = [ex]

        stats = curator.get_statistics()
        assert stats["total_examples"] == 1
        assert "lessons_store" in stats["sources"]
        assert "avg_input_length" in stats
        assert "avg_output_length" in stats

    def test_curator_clear(self, tmp_path):
        """clear() empties the examples list."""
        from venom_module_academy.services.academy.dataset_curator import TrainingExample

        curator = self._make_curator(tmp_path)
        curator.examples = [TrainingExample("i", "x" * 20, "y" * 20)]
        curator.clear()
        assert len(curator.examples) == 0

    def test_collect_from_lessons_synthetic_flag(self, tmp_path):
        """collect_from_lessons correctly sets synthetic flag from tags."""
        mock_lesson = MagicMock()
        mock_lesson.result = "sukces done"
        mock_lesson.situation = "situation for task"
        mock_lesson.action = "action taken"
        mock_lesson.feedback = "good feedback"
        mock_lesson.lesson_id = "lesson-2"
        mock_lesson.timestamp = "2024-01-01"
        mock_lesson.tags = ["synthetic"]
        mock_lesson.metadata = {}

        mock_store = MagicMock()
        mock_store.get_all_lessons = MagicMock(return_value=[mock_lesson])

        curator = self._make_curator(tmp_path, lessons_store=mock_store)
        count = curator.collect_from_lessons()
        assert count == 1
        assert curator.examples[0].metadata["synthetic"] is True
