from contextvars import ContextVar
from threading import Event

import numpy as np
import pytest

from alphacore.environments.robotics.png_pipeline import PngPipeline


def test_frames_are_copied_context_preserved_and_all_drained():
    ready = Event()
    context = ContextVar("frame_scope", default="missing")
    observed = []

    def encode(image):
        assert ready.wait(5)
        observed.append(context.get())
        return image.tobytes()

    pipeline = PngPipeline(encode)
    frame = np.arange(24, dtype=np.uint8).reshape(2, 4, 3)
    expected = frame.tobytes()
    token = context.set("episode")
    try:
        futures = pipeline.submit_many({"left": frame, "right": frame})
    finally:
        context.reset(token)
    frame[:] = 0
    ready.set()
    pipeline.finish(futures)
    assert [future.result() for future in futures.values()] == [expected, expected]
    pipeline.close()
    assert observed == ["episode", "episode"]
    assert pipeline.stats["submitted"] == pipeline.stats["completed"] == 2
    assert pipeline.stats["failed"] == 0
    assert pipeline.stats["peak_pending"] <= 4


def test_close_surfaces_unconsumed_encoder_failure_and_is_idempotent():
    def encode(_):
        raise OSError("encoder failed")

    pipeline = PngPipeline(encode)
    pipeline.submit_many({"frame": np.zeros((2, 2, 3), dtype=np.uint8)})
    with pytest.raises(OSError, match="encoder failed"):
        pipeline.close()
    pipeline.close()
    assert pipeline.stats["failed"] == 1
    with pytest.raises(RuntimeError, match="closed"):
        pipeline.submit_many({"frame": np.zeros((2, 2, 3), dtype=np.uint8)})


def test_many_frames_can_progress_with_a_bounded_inflight_queue():
    pipeline = PngPipeline(lambda image: image.tobytes(), workers=1, max_pending=2)
    frames = {str(i): np.full((2, 2, 3), i, dtype=np.uint8) for i in range(12)}
    futures = pipeline.submit_many(frames)
    pipeline.close()
    assert len(futures) == pipeline.stats["completed"] == 12
    assert pipeline.stats["peak_pending"] <= 2
    assert all(future.result() == frames[name].tobytes() for name, future in futures.items())


def test_existing_png_codec_retains_exact_encoded_bytes():
    from alphacore.environments.robotics.imaging import encode_png

    image = np.arange(120, dtype=np.uint8).reshape(5, 8, 3)[::-1]
    expected = encode_png(image)
    pipeline = PngPipeline(encode_png)
    futures = pipeline.submit_many({"image": image})
    pipeline.close()
    assert futures["image"].result() == expected


@pytest.mark.parametrize("workers,pending", [(0, 4), (3, 2), (True, 4), (2, 1.5)])
def test_invalid_limits_fail_before_starting_threads(workers, pending):
    with pytest.raises(ValueError):
        PngPipeline(bytes, workers=workers, max_pending=pending)
