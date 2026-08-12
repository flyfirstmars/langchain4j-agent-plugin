# LangChain4j Anthropic SDK — Reference Patterns

> **Version baseline**: LangChain4j `1.18.1` / `1.18.1-beta28`; AWS Bedrock-hosted Claude via `langchain4j-bedrock` `1.18.1`; August 2026

## Table of Contents

1. [Module Selection Decision Matrix](#1-module-selection-decision-matrix)
2. [langchain4j-anthropic — Core Patterns](#2-langchain4j-anthropic--core-patterns)
3. [Tool Use & Server Tools](#3-tool-use--server-tools)
4. [Prompt Caching](#4-prompt-caching)
5. [Extended Thinking](#5-extended-thinking)
6. [Batch API](#6-batch-api)
7. [AWS Bedrock — Claude via Bedrock](#7-aws-bedrock--claude-via-bedrock)
8. [Structured Outputs](#8-structured-outputs)
9. [Vision, PDF Input, and Agent Skills Document Generation](#9-vision-pdf-input-and-agent-skills-document-generation)
10. [Spring Boot Wiring](#10-spring-boot-wiring)
11. [Maven Dependencies](#11-maven-dependencies)

---

## 1. Module Selection Decision Matrix

```
Need standard Anthropic API + Spring Boot (Boot 3.x)?
  → langchain4j-anthropic + langchain4j-anthropic-spring-boot-starter

Need standard Anthropic API on Spring Boot 4?
  → langchain4j-anthropic + manual @Bean (no Boot 4 starter published)

Need extended thinking / reasoning?
  → AnthropicChatModel with thinkingType("enabled") + thinkingBudgetTokens(N)

Need prompt caching (large system prompts, tools, repeated context)?
  → AnthropicChatModel with cacheSystemMessages(true) / cacheTools(true)

Need offline/high-volume batch processing?
  → AnthropicBatchChatModel

Need Anthropic-hosted server-side tools (web search, code execution)?
  → AnthropicChatModel with serverTools(...)

Need native document generation (.xlsx/.pptx/.docx/.pdf)?
  → AnthropicChatModel with skills(AnthropicSkill.XLSX, ...) + beta header opt-in

Need Claude via AWS Bedrock (existing AWS infra, IAM auth)?
  → langchain4j-bedrock, BedrockChatModel.builder().modelId("us.anthropic.claude-...")
```

---

## 2. langchain4j-anthropic — Core Patterns

### 2.1 Blocking Chat Model

```java
import dev.langchain4j.model.anthropic.AnthropicChatModel;

ChatModel model = AnthropicChatModel.builder()
    .apiKey(System.getenv("ANTHROPIC_API_KEY"))
    .modelName("claude-sonnet-4-5-20250929")
    .temperature(0.3)
    .maxTokens(2000)
    .logRequests(false)    // set true for debug only
    .logResponses(false)
    .build();

ChatResponse response = model.chat(UserMessage.from("Summarize this contract clause."));
String text = response.aiMessage().text();
```

### 2.2 Spring Boot AI Service

```java
@AiService
interface SupportAssistant {
    @SystemMessage("You are a helpful support agent.")
    String chat(@MemoryId String userId, @UserMessage String message);
}

@AiService
interface ExtractorAssistant {
    Invoice extractInvoice(String documentText);    // auto-infers JSON schema via tool-forced extraction
    List<String> extractKeywords(String text);
    Sentiment classifySentiment(String text);        // enum return type
}
```

### 2.3 Per-Request Parameters

```java
ChatResponse response = model.chat(ChatRequest.builder()
    .messages(
        SystemMessage.from("You are a precise legal assistant."),
        UserMessage.from("Explain the indemnification clause."))
    .parameters(AnthropicChatRequestParameters.builder()
        .modelName("claude-opus-4-1-20250805")
        .temperature(0.1)
        .maxTokens(1500)
        .stopSequences(List.of("END"))
        .build())
    .build());

int inputTokens = response.metadata().tokenUsage().inputTokenCount();
int outputTokens = response.metadata().tokenUsage().outputTokenCount();
```

### 2.4 Streaming Chat Model + AI Service TokenStream

```java
@Bean
StreamingChatModel streamingChatModel(@Value("${anthropic.api-key}") String key) {
    return AnthropicStreamingChatModel.builder()
        .apiKey(key)
        .modelName("claude-sonnet-4-5-20250929")
        .build();
}

@AiService(wiringMode = EXPLICIT, streamingChatModel = "streamingChatModel")
interface StreamingAssistant {
    @SystemMessage("You are a helpful assistant.")
    TokenStream chat(@MemoryId String userId, @UserMessage String message);
}

@RestController
@RequestMapping("/api/chat")
class ChatController {

    private final StreamingAssistant assistant;

    ChatController(StreamingAssistant assistant) {
        this.assistant = assistant;
    }

    @GetMapping(value = "/stream", produces = MediaType.TEXT_EVENT_STREAM_VALUE)
    Flux<ServerSentEvent<String>> streamChat(@RequestParam String userId, @RequestParam String message) {
        return Flux.create(sink -> assistant.chat(userId, message)
            .onPartialResponse(token -> sink.next(ServerSentEvent.builder(token).build()))
            .onCompleteResponse(r -> sink.next(ServerSentEvent.builder("[DONE]").build()))
            .onError(sink::error)
            .start());
    }
}
```

---

## 3. Tool Use & Server Tools

### 3.1 Local Tools (standard tool-calling)

```java
ChatModel toolModel = AnthropicChatModel.builder()
    .apiKey(System.getenv("ANTHROPIC_API_KEY"))
    .modelName("claude-sonnet-4-5-20250929")
    .disableParallelToolUse(false)   // default: parallel tool calls allowed
    .build();

@AiService
interface WeatherAssistant {
    String chat(@UserMessage String message);
}

@Component
class WeatherTools {
    @Tool("Get the current weather for a city")
    String getWeather(@P("city name, e.g. 'Paris'") String city) {
        // ...
        return "Sunny, 22C";
    }
}
```

### 3.2 Forced Tool Choice

```java
ChatRequest forcedToolRequest = ChatRequest.builder()
    .messages(UserMessage.from("What's the weather in Tokyo?"))
    .toolSpecifications(weatherToolSpec)
    .parameters(AnthropicChatRequestParameters.builder()
        .toolChoiceName("getWeather")   // force this specific tool
        .build())
    .build();
```

### 3.3 Server Tools (Anthropic-hosted)

```java
// Server tools execute on Anthropic's infrastructure — no local tool implementation needed
ChatModel serverToolModel = AnthropicChatModel.builder()
    .apiKey(System.getenv("ANTHROPIC_API_KEY"))
    .modelName("claude-sonnet-4-5-20250929")
    .serverTools(AnthropicServerTool.WEB_SEARCH)
    .returnServerToolResults(true)     // surface raw server-tool results, not just the synthesized answer
    .build();

ChatResponse r = serverToolModel.chat(UserMessage.from("What happened in the news today about AI regulation?"));
```

---

## 4. Prompt Caching

```java
// Caching is opt-in — must explicitly enable for system messages and/or tool definitions
ChatModel cachedModel = AnthropicChatModel.builder()
    .apiKey(System.getenv("ANTHROPIC_API_KEY"))
    .modelName("claude-sonnet-4-5-20250929")
    .cacheSystemMessages(true)   // cache large, static system prompts
    .cacheTools(true)            // cache tool definitions when the tool catalog is stable
    .returnCacheDiagnostics(true)
    .build();

ChatResponse response = cachedModel.chat(
    SystemMessage.from(LARGE_STATIC_KNOWLEDGE_BASE_PROMPT),  // cached after first call
    UserMessage.from("What's our return policy for electronics?"));

// Inspect cache behavior via response metadata (exact accessor depends on the metadata API surface —
// use returnCacheDiagnostics(true) and log response.metadata() to confirm hit/miss/creation counts)
```

**Guidance**: cache only content that is stable across many requests (system prompts, tool catalogs, long reference documents). Caching content that changes every call adds cache-write cost with no reuse benefit.

---

## 5. Extended Thinking

```java
ChatModel thinkingModel = AnthropicChatModel.builder()
    .apiKey(System.getenv("ANTHROPIC_API_KEY"))
    .modelName("claude-opus-4-1-20250805")
    .thinkingType("enabled")
    .thinkingBudgetTokens(8000)   // MUST be strictly less than maxTokens
    .maxTokens(16000)
    .returnThinking(true)         // include thinking blocks in the response
    .sendThinking(true)           // resend prior thinking blocks on the next turn (multi-turn + tools)
    .build();

ChatResponse response = thinkingModel.chat(
    UserMessage.from("Design a rate-limiting algorithm for a multi-tenant API and justify the tradeoffs."));

// response.aiMessage() may contain both thinking content and the final answer when returnThinking(true)
```

**Critical constraint**: `thinkingBudgetTokens` must be strictly less than `maxTokens`. A request where the thinking budget meets or exceeds the total token budget is rejected by the Anthropic API — flag this during review or scaffold generation.

---

## 6. Batch API

```java
import dev.langchain4j.model.anthropic.AnthropicBatchChatModel;

AnthropicBatchChatModel batchModel = AnthropicBatchChatModel.builder()
    .apiKey(System.getenv("ANTHROPIC_API_KEY"))
    .modelName("claude-sonnet-4-5-20250929")
    .build();

// Submit a batch of independent requests
List<ChatRequest> requests = documents.stream()
    .map(doc -> ChatRequest.builder()
        .messages(UserMessage.from("Classify this document: " + doc))
        .build())
    .toList();

String batchId = batchModel.createBatch(requests);

// Poll / retrieve later (results may take up to 24h)
BatchStatus status = batchModel.retrieveBatchStatus(batchId);
if (status.isCompleted()) {
    List<ChatResponse> results = batchModel.retrieveBatchResults(batchId);
}

// Cancel an in-flight batch if no longer needed
batchModel.cancelBatch(batchId);
```

Use the Batch API only for non-interactive, latency-tolerant workloads (bulk classification, nightly reprocessing, dataset labeling) — never on a request/response path a user is waiting on.

---

## 7. AWS Bedrock — Claude via Bedrock

```java
import dev.langchain4j.model.bedrock.BedrockChatModel;

// Same builder class as every other Bedrock-hosted model — Claude is selected purely by modelId
ChatModel bedrockClaude = BedrockChatModel.builder()
    .region(Region.US_EAST_1)
    .modelId("us.anthropic.claude-sonnet-4-20250514-v1:0")   // region-prefixed inference-profile ID
    .temperature(0.3)
    .maxTokens(2000)
    .build();

StreamingChatModel bedrockClaudeStreaming = BedrockStreamingChatModel.builder()
    .region(Region.US_EAST_1)
    .modelId("us.anthropic.claude-sonnet-4-20250514-v1:0")
    .build();

// Credentials: default AWS credential provider chain (IAM role in production).
// Do NOT hardcode static AWS access keys in application code or config files.
```

**Note**: Anthropic-specific builder parameters (`thinkingType`, `cacheSystemMessages`, `serverTools`, `skills`, etc.) are **not available** on the Bedrock path — Bedrock exposes a provider-agnostic parameter surface shared across all hosted foundation models. Use the direct `langchain4j-anthropic` module when any of those capabilities are required.

---

## 8. Structured Outputs

```java
// LangChain4j infers the JSON schema from the return type and drives extraction via forced tool use
record Address(String street, String city, String country, String postalCode) {}
record Invoice(String invoiceId, Address billingAddress, double total, LocalDate date) {}

@AiService
interface InvoiceExtractor {
    @SystemMessage("Extract the invoice details precisely. Use null for missing fields.")
    Invoice extractInvoice(String documentText);
}

InvoiceExtractor extractor = AiServices.builder(InvoiceExtractor.class)
    .chatModel(model)
    .build();

Invoice invoice = extractor.extractInvoice(documentText);
```

Claude has no OpenAI-style `response_format` JSON mode — LangChain4j's tool-forced extraction is the only and correct mechanism here. Do not attempt to configure a native "JSON mode" flag for Anthropic models.

---

## 9. Vision, PDF Input, and Agent Skills Document Generation

### 9.1 Image Input

```java
UserMessage imageMsg = UserMessage.from(
    TextContent.from("What is shown in this image?"),
    ImageContent.from("https://example.com/photo.jpg"));

UserMessage base64ImageMsg = UserMessage.from(
    TextContent.from("Describe the chart:"),
    ImageContent.from(base64EncodedString, "image/png"));
```

### 9.2 PDF Input (native document vision)

```java
import dev.langchain4j.data.document.PdfFileContent;

// Claude reads PDF pages directly (text + visual layout) — no external OCR/extraction step needed
UserMessage pdfMsg = UserMessage.from(
    TextContent.from("Summarize the key findings in this report."),
    PdfFileContent.from("https://example.com/report.pdf"));

UserMessage base64PdfMsg = UserMessage.from(
    TextContent.from("Extract every line item from this invoice."),
    PdfFileContent.from(base64EncodedPdf));
```

### 9.3 Agent Skills — Native Document Generation

```java
import dev.langchain4j.model.anthropic.AnthropicSkill;

// Enables Claude to generate real downloadable documents server-side.
// Requires the corresponding beta header opt-in — check the current beta identifier
// against the official docs before shipping, as beta feature headers can change across releases.
ChatModel docGenModel = AnthropicChatModel.builder()
    .apiKey(System.getenv("ANTHROPIC_API_KEY"))
    .modelName("claude-opus-4-1-20250805")
    .beta("skills-2025-...")   // confirm exact beta identifier against current docs
    .skills(AnthropicSkill.XLSX, AnthropicSkill.PPTX, AnthropicSkill.DOCX, AnthropicSkill.PDF)
    .build();

ChatResponse response = docGenModel.chat(
    UserMessage.from("Generate a quarterly sales summary spreadsheet from this data: ..."));
```

**Do not confuse this with LangChain4j's own Skills system** (`langchain4j-skills`, `FileSystemSkillLoader`/`ClassPathSkillLoader` + `Skills.from(...)`, reviewed by `langchain4j-review` §8 and scaffolded by `langchain4j-scaffold`). Anthropic's `skills(...)` builder parameter is a server-side, Anthropic-hosted document-generation capability with its own beta opt-in — it has no relation to `SKILL.md` files or LangChain4j's tool-catalog loader mechanism.

---

## 10. Spring Boot Wiring

### 10.1 Full Spring Boot config (Boot 3.x — langchain4j-anthropic-spring-boot-starter)

```yaml
langchain4j:
  anthropic:
    chat-model:
      api-key: ${ANTHROPIC_API_KEY}
      model-name: claude-sonnet-4-5-20250929
      temperature: 0.3
      max-tokens: 2000
      timeout: PT60S
      log-requests: false
      log-responses: false
    streaming-chat-model:
      api-key: ${ANTHROPIC_API_KEY}
      model-name: claude-sonnet-4-5-20250929
```

```java
@AiService
interface SupportAssistant {
    @SystemMessage("You are a helpful support agent.")
    String chat(@MemoryId String userId, @UserMessage String message);
}
```

### 10.2 Manual @Bean wiring (Spring Boot 4 — no starter published)

```java
@Configuration
public class AnthropicConfig {

    @Value("${anthropic.api-key}")
    private String apiKey;

    @Value("${anthropic.model:claude-sonnet-4-5-20250929}")
    private String modelName;

    @Bean("anthropicChatModel")
    ChatModel anthropicChatModel() {
        return AnthropicChatModel.builder()
                .apiKey(apiKey)
                .modelName(modelName)
                .build();
    }

    @Bean("anthropicStreamingModel")
    StreamingChatModel anthropicStreamingModel() {
        return AnthropicStreamingChatModel.builder()
                .apiKey(apiKey)
                .modelName(modelName)
                .build();
    }
}

@AiService(wiringMode = EXPLICIT, chatModel = "anthropicChatModel")
interface ExtractorService {
    Invoice extractInvoice(String text);
}

@AiService(wiringMode = EXPLICIT, streamingChatModel = "anthropicStreamingModel")
interface StreamingService {
    TokenStream chat(String message);
}
```

### 10.3 Multiple providers in one app (Anthropic + Bedrock fallback)

```java
@Configuration
public class MultiProviderConfig {

    @Bean("primaryModel")
    ChatModel primaryModel(@Value("${anthropic.api-key}") String key) {
        return AnthropicChatModel.builder()
            .apiKey(key)
            .modelName("claude-sonnet-4-5-20250929")
            .build();
    }

    // AWS Bedrock fallback — no direct Anthropic API key required, uses IAM auth
    @Bean("bedrockFallbackModel")
    ChatModel bedrockFallbackModel() {
        return BedrockChatModel.builder()
            .region(Region.US_EAST_1)
            .modelId("us.anthropic.claude-sonnet-4-20250514-v1:0")
            .build();
    }
}

@AiService(wiringMode = EXPLICIT, chatModel = "primaryModel")
interface PrimaryAssistant { String chat(String message); }

@AiService(wiringMode = EXPLICIT, chatModel = "bedrockFallbackModel")
interface FallbackAssistant { String chat(String message); }
```

---

## 11. Maven Dependencies

```xml
<!-- ── langchain4j core (always required) ─────────────────────────────────── -->
<dependency>
    <groupId>dev.langchain4j</groupId>
    <artifactId>langchain4j</artifactId>
    <version>1.18.1</version>
</dependency>

<!-- ── Spring Boot 3 starter (core) ─────────────────────────────────────────── -->
<dependency>
    <groupId>dev.langchain4j</groupId>
    <artifactId>langchain4j-spring-boot-starter</artifactId>
    <version>1.18.1-beta28</version>
</dependency>

<!-- ── Direct Anthropic API ──────────────────────────────────────────────────── -->
<dependency>
    <groupId>dev.langchain4j</groupId>
    <artifactId>langchain4j-anthropic</artifactId>
    <version>1.18.1</version>
</dependency>
<!-- Spring Boot 3 starter — no Spring Boot 4 variant exists -->
<dependency>
    <groupId>dev.langchain4j</groupId>
    <artifactId>langchain4j-anthropic-spring-boot-starter</artifactId>
    <version>1.18.1-beta28</version>
</dependency>

<!-- ── AWS Bedrock-hosted Claude (alternative to direct Anthropic API) ───────── -->
<dependency>
    <groupId>dev.langchain4j</groupId>
    <artifactId>langchain4j-bedrock</artifactId>
    <version>1.18.1</version>
</dependency>

<!-- ── Observability (always include) ───────────────────────────────────────── -->
<dependency>
    <groupId>dev.langchain4j</groupId>
    <artifactId>langchain4j-micrometer</artifactId>
    <version>1.18.1-beta28</version>
</dependency>
```

**Required environment variables:**

| Variable | Used by | Value |
|----------|---------|-------|
| `ANTHROPIC_API_KEY` | `langchain4j-anthropic` | API key from console.anthropic.com |
| `AWS_REGION` / AWS credential chain | `langchain4j-bedrock` | AWS region + IAM role or credentials with Bedrock invoke permissions |
