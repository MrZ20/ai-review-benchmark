# Model Runner Changes

Delay an import until worker setup if importing it in the parent process would initialize the accelerator.

Explain new `model_runner` behavior in the PR for architectural review.

Your PR must explain:

- Why existing extension points cannot cover the new behavior
- The performance implications on NPU hardware
- Compatibility with existing model implementations
- Long-term maintainability and test coverage

**NPU Model Runner Files:**

- `vllm_ascend/worker/v2/model_runner.py` - vLLM v2 model runner
