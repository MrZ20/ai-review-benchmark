# Structured Output Guide

## Overview

### What is structured output?

LLMs can be unpredictable when you need output in specific formats. Think of asking a model to generate JSON without guidance: it might produce valid text that breaks the JSON specification. **Structured Output (also known as Guided Decoding)** enables LLMs to generate outputs that follow a desired structure while preserving the non-deterministic nature of the system.

Choose a schema that matches the response your client expects. For example, require a string field called `city` in a JSON object while leaving the city name up to the model.

Diagram of a schema constraining model output to the desired structure.

![guided decoding](./images/structured_output_1.png)

## Usage in vLLM Ascend

Currently, the usage of structured output feature in vLLM-Ascend is totally the same as that in vLLM.

Find more examples and explanations about these usages in [vLLM official document](https://docs.vllm.ai/en/stable/features/structured_outputs/).
