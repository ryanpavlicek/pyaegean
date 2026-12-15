# aegean.ai

Multi-provider AI clients and grounded philological capabilities. Supported
providers are Anthropic (`[anthropic]`), OpenAI (`[openai]`), xAI Grok
(`[grok]`), Google Gemini (`[gemini]`), OpenRouter (`[openrouter]`), and the
zero-dependency stdlib HTTP `local` client (`[local]`) for Ollama, LM Studio,
and `llama-server`. Core capabilities cover `translate`, `verify_translation`,
`gloss`, `decipher_hypotheses`, `nlp_assist`, and grounded evaluation
(`run_eval`, `score_text`); every generative output returns an
`ExploratoryResult` carrying its provider, prompt version, and grounding trace.

On the command line, `aegean ai` exposes `translate`, `translate-local`,
`local-setup`, `gloss`, `hypotheses`, `eval`, and `providers`. For parse-grounded
hybrid translation and the local Ancient Greek GGUF translator
(`pyaegean-grc-gemma4-12b`, with automatic long-passage chunking, token
streaming, and offline translation memory), see [`aegean.translate`](translate.md).

::: aegean.ai
