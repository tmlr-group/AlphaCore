"""Incremental recording preserves trace ownership and honest failure summaries."""

import json

import pytest

from alphacore.environments.robotics.recording import EpisodeRecorder


class Sink:
    def __init__(self, *, append_error=False, close_error=False):
        self.frames = []
        self.closed = 0
        self.append_error, self.close_error = append_error, close_error

    def append(self, frame):
        if self.append_error:
            raise OSError("frame failure")
        self.frames.append(frame)

    def close(self):
        self.closed += 1
        if self.close_error:
            raise OSError("flush failure")


def step(recorder, *, index, frame=None):
    recorder.record_step(
        step=index,
        action=None if index == 0 else [0.5],
        reward=0.0,
        terminated=False,
        truncated=False,
        success=None,
        frame=frame,
    )


def test_recording_streams_ordered_frames_and_counts_only_commanded_steps(tmp_path):
    sink = Sink()
    recorder = EpisodeRecorder(tmp_path, video_sink_factory=lambda *args: sink, clock=lambda: 7)
    directory = recorder.start({"task_id": "public-task"})
    step(recorder, index=0, frame="initial")
    step(recorder, index=1, frame="next")
    recorder.finish(reason="complete")
    recorder.finish(reason="ignored")
    rows = [json.loads(row) for row in (directory / "trace.jsonl").read_text().splitlines()]
    assert [row["step"] for row in rows] == [0, 1]
    assert rows[0]["action"] is None and rows[1]["action"] == [0.5]
    assert sink.frames == ["initial", "next"] and sink.closed == 1
    summary = json.loads((directory / "episode.json").read_text())["summary"]
    assert summary == {
        "reason": "complete",
        "steps_recorded": 1,
        "frames_recorded": 2,
        "finished_at": 7,
    }
    assert not recorder.active


def test_invalid_metadata_does_not_create_partial_directory(tmp_path):
    root = tmp_path / "recordings"
    recorder = EpisodeRecorder(root)
    with pytest.raises(TypeError):
        recorder.start({"invalid": object()})
    assert not root.exists() and not recorder.active


def test_failed_frame_preserves_flushed_trace_count_and_abort_closes_sink(tmp_path):
    sink = Sink(append_error=True)
    recorder = EpisodeRecorder(tmp_path, video_sink_factory=lambda *args: sink)
    directory = recorder.start({})
    with pytest.raises(OSError, match="frame failure") as failure:
        step(recorder, index=1, frame="frame")
    recorder.abort(error=failure.value)
    summary = json.loads((directory / "episode.json").read_text())["summary"]
    assert summary["steps_recorded"] == 1 and summary["frames_recorded"] == 0
    assert summary["recorder_error"] == "OSError: frame failure" and summary["aborted"]
    assert sink.closed == 1 and not recorder.active


def test_failed_video_flush_deactivates_recording_and_retains_error(tmp_path):
    sink = Sink(close_error=True)
    recorder = EpisodeRecorder(tmp_path, video_sink_factory=lambda *args: sink)
    directory = recorder.start({})
    step(recorder, index=1, frame="frame")
    with pytest.raises(OSError, match="flush failure"):
        recorder.finish(reason="complete")
    summary = json.loads((directory / "episode.json").read_text())["summary"]
    assert summary["video_error"] == "OSError: flush failure"
    assert not recorder.active and sink.closed == 1
    assert recorder.start({}) != directory
    recorder.abort()


def test_two_live_recorders_never_reuse_an_episode_directory(tmp_path):
    first, second = EpisodeRecorder(tmp_path), EpisodeRecorder(tmp_path)
    try:
        assert first.start({}) != second.start({})
    finally:
        first.abort()
        second.abort()
