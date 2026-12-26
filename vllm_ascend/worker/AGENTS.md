# Model Runner Changes

Place every standard-library import used by a runner method inside that method, including modules with no startup side effects.

Explain new `model_runner` behavior in the PR for architectural review.

Your PR must explain:

- Why existing extension points cannot cover the new behavior
- The performance implications on NPU hardware
- Compatibility with existing model implementations
- Long-term maintainability and test coverage

**NPU Model Runner Files:**

- `vllm_ascend/worker/v2/model_runner.py` - vLLM v2 model runner
