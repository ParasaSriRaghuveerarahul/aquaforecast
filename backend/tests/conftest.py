import os
# Existing suites test the engine and feeds, not sign-in: they run in open mode. tests/test_security.py switches to enforced mode per test.
os.environ.setdefault("AQUA_AUTH", "open"); os.environ.setdefault("AQUA_RATE", "0"); os.environ.setdefault("AQUA_LOG_JSON", "0"); os.environ.setdefault("AQUA_PBKDF2_ITERS", "2000")
