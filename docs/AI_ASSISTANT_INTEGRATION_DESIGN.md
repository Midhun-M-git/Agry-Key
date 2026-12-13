# Agry-Key — Remote AI Assistant Integration Design

**Principle:** The LLM is strictly an **explanation and communication layer** (English & Malayalam). All agronomic feasibility, MCDA ranking, LP/MILP allocation, yield, price, transport, and net return calculations remain deterministic/separately validated in M1–M7.

---

## 1. Provider Selection & Free-Tier Budget

- **Primary Provider:** **Cloudflare Workers AI** (`10,000 Neurons/day` free, resets `00:00 UTC`).
  - Recommended model: `@cf/meta/llama-3.1-8b-instruct-fast` (low Neuron cost per token, strong JSON/instruction compliance, low latency) or `@cf/google/gemma-3-12b-it` for Malayalam clarity (benchmark both on English + Malayalam agricultural prompts in Stage 3 before locking).
- **Fallback Provider:** **Groq Free Tier** (`llama-3.1-8b-instant`, `1,000 RPD`, `200,000 TPD`, `30 RPM`).
- **Final Fallback (Zero-Failure Guarantee):** Deterministic Agry-Key explanation text from M1–M5 `DecisionPlanResponse` + `status: "AI_UNAVAILABLE"`.
- **Credential Protection:** Provider tokens (`CF_ACCOUNT_ID`, `CF_API_TOKEN`, `GROQ_API_KEY`) live **only** in Render environment variables (or Cloudflare Worker Secrets). Never shipped in the Flutter APK.

---

## 2. Authenticated API Contract (`POST /api/v1/ai/chat`)

1. **Authenticate:** `Depends(get_current_user)` — derives `farmer_profile_id` strictly from `current_user.id`. Never accepts client-supplied `farmer_profile_id` to read another farmer's data.
2. **Validate Request:** `question` (`max_length=500`), `language` (`en` | `ml`), optional `crop_name` / `decision_context_id`.
3. **Atomic Quotas (PostgreSQL `ai_usage_quotas`):**
   - Per-farmer daily quota: **`10` AI requests/farmer/day** (ensures 100 farmers cannot starve one another).
   - Global daily quota: **`500` AI requests/day** (keeps token/Neuron usage safely inside Cloudflare `10,000 Neurons/day` and Groq `1,000 RPD`).
   - Enforced atomically via SQL `INSERT ... ON CONFLICT DO UPDATE ... WHERE count < limit` (no race conditions).
4. **Grounded Context Assembly:** Fetches only the authenticated farmer's `FarmerProfile`, latest `SavedFarmProfile`, and verified M1–M7 outputs (explicitly tagging `observed`, `model_estimate`, `forecast`, `missing_information`, and `warnings` — no PII like phone numbers sent to external LLM).
5. **Inference & Circuit Breaker:**
   - `max_input_tokens <= 1,200`, `max_output_tokens <= 350`, HTTP `timeout = 12s`, max `5` concurrent in-flight LLM calls (`asyncio.Semaphore(5)`).
   - Circuit breaker opens for `60s` after `3` consecutive provider failures/429s, routing to Groq fallback or deterministic explanation.
6. **Structured Response:**
   - Returns `status` (`"OK"` | `"QUOTA_EXHAUSTED"` | `"AI_UNAVAILABLE"`), `answer`, `deterministic_summary`, `provenance_labels`, `remaining_daily_quota`, `provider_used`.
   - Flutter displays `deterministic_summary` cleanly whenever AI is unavailable or quota-exhausted.
