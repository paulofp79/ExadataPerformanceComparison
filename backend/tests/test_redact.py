import logging

from app.redact import MASK, RedactingFilter, Redactor


def test_text_and_obj():
    r = Redactor(["abc", "abcdef"])
    assert r.text("x abcdef y abc") == f"x {MASK} y {MASK}"
    assert r.obj({"a": ["abc", 1], "b": ("abc",)}) == {"a": [MASK, 1], "b": (MASK,)}


def test_empty_secret_ignored():
    r = Redactor([""])
    assert not r and r.text("hello") == "hello"


def test_logging_filter_masks_args_and_exceptions(caplog):
    r = Redactor(["hunter2"])
    logger = logging.getLogger("test.redact")
    caplog.handler.addFilter(RedactingFilter(r))
    with caplog.at_level(logging.INFO, logger="test.redact"):
        logger.info("password is %s", "hunter2")
        try:
            raise RuntimeError("boom hunter2")
        except RuntimeError:
            logger.exception("failed")
    assert "hunter2" not in caplog.text
    assert MASK in caplog.text
