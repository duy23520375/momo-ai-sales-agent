import pytest

from app.main import app


@pytest.fixture(autouse=True)
def reset_demo_rate_limiter() -> None:
    app.state.demo_rate_limiter.buckets.clear()
