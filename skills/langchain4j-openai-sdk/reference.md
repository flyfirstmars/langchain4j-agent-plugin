# LangChain4j OpenAI SDK — Reference Patterns

> **Version baseline**: LangChain4j `1.18.1` / `1.18.1-beta28` (official module); `openai-java` `4.41.0` (bundled in official module); direct SDK `4.44.0`; August 2026

## Table of Contents

1. [Module Selection Decision Matrix](#1-module-selection-decision-matrix)
2. [langchain4j-open-ai — Core Patterns](#2-langchain4j-open-ai--core-patterns)
3. [langchain4j-open-ai-official — Core Patterns](#3-langchain4j-open-ai-official--core-patterns)
4. [Azure OpenAI — Classic vs v1 API](#4-azure-openai--classic-vs-v1-api)
5. [GitHub Models and Cross-Provider](#5-github-models-and-cross-provider)
6. [Reasoning Models](#6-reasoning-models)
7. [Structured Outputs](#7-structured-outputs)
8. [Streaming and Responses API](#8-streaming-and-responses-api)
9. [Embeddings](#9-embeddings)
10. [Spring Boot Wiring](#10-spring-boot-wiring)
11. [Maven Dependencies](#11-maven-dependencies)

---

## 1. Module Selection Decision Matrix

> **`langchain4j-github-models` is deprecated since 1.10.0.**
> For GitHub Models, use `langchain4j-open-ai-official` with `baseUrl("https://models.inference.ai.azure.com")` or `.isGitHubModels(true)`.

```
Need standard OpenAI.com + Spring Boot?
  → langchain4j-open-ai + langchain4j-open-ai-spring-boot-starter  (Boot 3)
  → langchain4j-open-ai + langchain4j-open-ai-spring-boot4-starter  (Boot 4, 4.0.5+)

Need Azure v1 API (/openai/v1/) or GitHub Models or DeepSeek?
  → langchain4j-open-ai-official (manual @Bean — no Spring Boot starter)

Need Microsoft Foundry (since 1.11.0)?
  → langchain4j-open-ai-official with isMicrosoftFoundry(true) + microsoftFoundryDeploymentName(name)
  → Do NOT use isAzure(true) for Foundry deployments

Need classic Azure (deployment-path + api-version)?
  → langchain4j-azure-open-ai

Need reasoning models (gpt-5.1, o-series)?
  → langchain4j-open-ai (has reasoning-effort) — preferred for Spring Boot
  → langchain4j-open-ai-official — preferred for Azure v1 or non-Spring

Need Responses API with sync calls, streaming cancellation, reasoning summaries, or encrypted reasoning?
  → OpenAiResponsesStreamingChatModel (custom REST)
  → OpenAiOfficialResponsesChatModel (official SDK, blocking)
  → OpenAiOfficialResponsesStreamingChatModel (official SDK)
```

---

## 2. langchain4j-open-ai — Core Patterns

### 2.1 Blocking Chat Model

```java
import dev.langchain4j.model.openai.OpenAiChatModel;
import dev.langchain4j.model.openai.OpenAiChatRequestParameters;
import static dev.langchain4j.model.openai.OpenAiChatModelCapability.RESPONSE_FORMAT_JSON_SCHEMA;

// ── Standard gpt-4o ─────────────────────────────────────────────────────────
ChatModel model = OpenAiChatModel.builder()
    .apiKey(System.getenv("OPENAI_API_KEY"))
    .modelName("gpt-4o")
    .defaultRequestParameters(OpenAiChatRequestParameters.builder()
        .temperature(0.3)
        .maxOutputTokens(2000)
        .build())
    .logRequests(false)    // set true for debug only
    .logResponses(false)
    .build();

// ── With JSON Schema structured output ──────────────────────────────────────
ChatModel structuredModel = OpenAiChatModel.builder()
    .apiKey(System.getenv("OPENAI_API_KEY"))
    .modelName("gpt-4o-mini")
    .supportedCapabilities(Set.of(RESPONSE_FORMAT_JSON_SCHEMA))
    .build();

// ── Spring Boot AI Service ───────────────────────────────────────────────────
@AiService
interface CustomerAssistant {
    @SystemMessage("You are a helpful customer support agent.")
    String chat(@MemoryId String userId, @UserMessage String message);
}

@AiService
interface ExtractorAssistant {
    Person extractPerson(String text);           // auto-infers JSON schema
    List<String> extractKeywords(String text);   // List<T> return type
    Sentiment classifySentiment(String text);    // Enum return type
}
```

### 2.2 Per-Request Parameters

```java
// Override model, temperature, reasoning for a single request
ChatResponse response = model.chat(ChatRequest.builder()
    .messages(
        SystemMessage.from("You are a helpful assistant."),
        UserMessage.from("Explain quantum entanglement"))
    .parameters(OpenAiChatRequestParameters.builder()
        .modelName("gpt-4o")
        .temperature(0.1)
        .maxOutputTokens(500)
        .stopSequences(List.of("END"))
        .build())
    .build());

String text = response.aiMessage().text();
int inputTokens = response.metadata().tokenUsage().inputTokenCount();
int outputTokens = response.metadata().tokenUsage().outputTokenCount();
```

### 2.3 Streaming Chat Model + AI Service TokenStream

```java
// Streaming model bean
@Bean
StreamingChatModel streamingChatModel(@Value("${openai.api-key}") String key) {
    return OpenAiStreamingChatModel.builder()
        .apiKey(key)
        .modelName("gpt-4o")
        .build();
}

// AI Service returning TokenStream
@AiService(wiringMode = EXPLICIT, streamingChatModel = "streamingChatModel")
interface StreamingAssistant {
    @SystemMessage("You are a helpful assistant.")
    TokenStream chat(@MemoryId String userId, @UserMessage String message);
}

// Spring WebFlux SSE controller
@RestController
@RequestMapping("/api/chat")
class ChatController {

    private final StreamingAssistant assistant;

    ChatController(StreamingAssistant assistant) {
        this.assistant = assistant;
    }

    @GetMapping(value = "/stream", produces = MediaType.TEXT_EVENT_STREAM_VALUE)
    Flux<ServerSentEvent<String>> streamChat(
            @RequestParam String userId,
            @RequestParam String message) {

        return Flux.create(sink -> {
            assistant.chat(userId, message)
                .onPartialResponse(token ->
                    sink.next(ServerSentEvent.builder(token).build()))
                .onCompleteResponse(r ->
                    sink.next(ServerSentEvent.builder("[DONE]").build()))
                .onError(sink::error)
                .start();
        });
    }
}
```

### 2.4 Image / Vision Input

```java
// Image from URL
UserMessage imageMsg = UserMessage.from(
    TextContent.from("What is shown in this image?"),
    ImageContent.from("https://example.com/photo.jpg")
);

// Image from base64
UserMessage base64Msg = UserMessage.from(
    TextContent.from("Describe the chart:"),
    ImageContent.from(base64EncodedString, "image/png")
);

ChatResponse r = model.chat(imageMsg);
```

---

## 3. langchain4j-open-ai-official — Core Patterns

### 3.1 Standard OpenAI.com

```java
import dev.langchain4j.model.openaiofficial.OpenAiOfficialChatModel;

// Reads OPENAI_API_KEY from environment automatically if .apiKey() omitted
ChatModel officialModel = OpenAiOfficialChatModel.builder()
    .apiKey(System.getenv("OPENAI_API_KEY"))
    .modelName("gpt-4o")
    .strictTools(true)         // strict JSON schema for @Tool parameters
    .strictJsonSchema(true)    // strict JSON schema for responseFormat
    .build();
```

### 3.2 Manual Spring Bean with explicit wiring

```java
@Configuration
public class OfficialOpenAiConfig {

    @Bean
    ChatModel openAiOfficialChatModel(
            @Value("${openai.api-key}") String apiKey,
            @Value("${openai.model:gpt-4o}") String model) {
        return OpenAiOfficialChatModel.builder()
                .apiKey(apiKey)
                .modelName(model)
                .strictTools(true)
                .strictJsonSchema(true)
                .build();
    }

    @Bean
    StreamingChatModel openAiOfficialStreamingModel(
            @Value("${openai.api-key}") String apiKey,
            @Value("${openai.model:gpt-4o}") String model) {
        return OpenAiOfficialStreamingChatModel.builder()
                .apiKey(apiKey)
                .modelName(model)
                .build();
    }
}

// Use wiringMode = EXPLICIT to select the right bean:
@AiService(wiringMode = EXPLICIT, chatModel = "openAiOfficialChatModel")
interface OfficialAssistant {
    Person extractPerson(String text);   // strict JSON schema auto-generated
}
```

### 3.3 Strict Structured Outputs (Official SDK)

```java
// POJO for structured extraction
record OrderSummary(
    String orderId,
    String customerName,
    List<LineItem> items,
    double totalAmount
) {}

record LineItem(String sku, int quantity, double unitPrice) {}

// AI Service — strict JSON schema sent automatically
@AiService(wiringMode = EXPLICIT, chatModel = "openAiOfficialChatModel")
interface OrderExtractor {
    @SystemMessage("Extract the order details from the text. Return complete JSON.")
    OrderSummary extractOrder(String orderText);
}

// Wiring
OrderExtractor extractor = context.getBean(OrderExtractor.class);
OrderSummary order = extractor.extractOrder("Customer Alice placed order ORD-001 for...");
```

---

## 4. Azure OpenAI — Classic vs v1 API

### 4.1 Classic API (langchain4j-azure-open-ai)

```java
import dev.langchain4j.model.azure.AzureOpenAiChatModel;

// API key
AzureOpenAiChatModel classicModel = AzureOpenAiChatModel.builder()
    .endpoint(System.getenv("AZURE_OPENAI_ENDPOINT"))  // https://name.openai.azure.com/
    .apiKey(System.getenv("AZURE_OPENAI_KEY"))
    .deploymentName("gpt-4o")                          // exact Azure deployment name
    .temperature(0.3)
    .maxTokens(2000)
    .build();

// Managed Identity (no API key)
AzureOpenAiChatModel identityModel = AzureOpenAiChatModel.builder()
    .endpoint(System.getenv("AZURE_OPENAI_ENDPOINT"))
    .tokenCredential(new DefaultAzureCredentialBuilder().build())
    .deploymentName("gpt-4o")
    .build();
```

Spring Boot (`langchain4j-azure-open-ai-spring-boot-starter`):

```yaml
langchain4j:
  azure-open-ai:
    chat-model:
      endpoint: ${AZURE_OPENAI_ENDPOINT}
      api-key: ${AZURE_OPENAI_KEY}
      deployment-name: gpt-4o
      temperature: 0.3
      max-tokens: 2000
      log-requests-and-responses: false
    embedding-model:
      endpoint: ${AZURE_OPENAI_ENDPOINT}
      api-key: ${AZURE_OPENAI_KEY}
      deployment-name: text-embedding-3-small
```

### 4.2 Azure v1 API — API Key (langchain4j-open-ai-official)

```java
// The openai-java SDK appends /chat/completions to whatever baseUrl you set
// → final URL: https://name.openai.azure.com/openai/v1/chat/completions ✅
ChatModel azureV1Model = OpenAiOfficialChatModel.builder()
    .baseUrl("https://YOUR-RESOURCE.openai.azure.com/openai/v1")
    .apiKey(System.getenv("AZURE_OPENAI_API_KEY"))
    .modelName("gpt-4o")           // sent in request body; no deployment path in URL
    // DO NOT set microsoftFoundryDeploymentName here — causes /openai/deployments/ doubling
    .build();
```

### 4.3 Azure v1 API — Entra ID / Managed Identity

```java
// Requires: com.azure:azure-identity
Credential tokenCredential = BearerTokenCredential.create(
    AuthenticationUtil.getBearerTokenSupplier(
        new DefaultAzureCredentialBuilder().build(),
        "https://cognitiveservices.azure.com/.default"));

ChatModel entraV1Model = OpenAiOfficialChatModel.builder()
    .baseUrl("https://YOUR-RESOURCE.openai.azure.com/openai/v1")
    .credential(tokenCredential)
    .isMicrosoftFoundry(true)   // REQUIRED: URL doesn't end in openai.azure.com → no auto-detect
    .modelName("gpt-4o")
    .build();
```

### 4.4 Decision: Classic vs v1 API

```
Using existing Azure prod workload with known deployment names?
  → langchain4j-azure-open-ai (classic, well-tested, full Azure SDK)

Need Azure v1 (/openai/v1/), no api-version, cross-provider models?
  → langchain4j-open-ai-official with baseUrl ending in /openai/v1
  → No microsoftFoundryDeploymentName if URL already has /openai/v1

Need Managed Identity on classic Azure?
  → langchain4j-azure-open-ai with tokenCredential(DefaultAzureCredentialBuilder)

Need Managed Identity on v1 Azure?
  → langchain4j-open-ai-official + BearerTokenCredential + isMicrosoftFoundry(true)
```

---

## 5. GitHub Models and Cross-Provider

> **`langchain4j-github-models` is deprecated since 1.10.0.** Use `langchain4j-open-ai-official` with
> `.isGitHubModels(true)` or explicit `baseUrl("https://models.inference.ai.azure.com")` instead.

```java
// ── GitHub Models (GITHUB_TOKEN from env) ───────────────────────────────────
// Preferred: replaces the deprecated langchain4j-github-models module
ChatModel githubModel = OpenAiOfficialChatModel.builder()
    .isGitHubModels(true)     // reads GITHUB_TOKEN; sets baseUrl to models.inference.ai.azure.com
    .modelName("gpt-4o")
    .build();

// ── GitHub Models (explicit) ─────────────────────────────────────────────────
ChatModel githubExplicit = OpenAiOfficialChatModel.builder()
    .baseUrl("https://models.inference.ai.azure.com")
    .apiKey(System.getenv("GITHUB_TOKEN"))
    .modelName("meta-llama-3-8b-instruct")
    .build();

// ── Microsoft Foundry — API key (since 1.11.0) ───────────────────────────────
// Use isMicrosoftFoundry(true) + microsoftFoundryDeploymentName; do NOT use isAzure(true)
ChatModel foundryModel = OpenAiOfficialChatModel.builder()
    .baseUrl("https://my-foundry-resource.openai.azure.com/openai/v1")
    .apiKey(System.getenv("FOUNDRY_API_KEY"))
    .isMicrosoftFoundry(true)
    .microsoftFoundryDeploymentName("my-deployment")
    .modelName("gpt-4o")
    .build();

// ── Microsoft Foundry — Managed Identity ─────────────────────────────────────
Credential foundryCredential = BearerTokenCredential.create(
    AuthenticationUtil.getBearerTokenSupplier(
        new DefaultAzureCredentialBuilder().build(),
        "https://cognitiveservices.azure.com/.default"));

ChatModel foundryMsiModel = OpenAiOfficialChatModel.builder()
    .baseUrl("https://my-foundry-resource.openai.azure.com/openai/v1")
    .credential(foundryCredential)
    .isMicrosoftFoundry(true)
    .microsoftFoundryDeploymentName("my-deployment")
    .modelName("gpt-4o")
    .build();

// ── DeepSeek via Azure Foundry ───────────────────────────────────────────────
ChatModel deepSeekModel = OpenAiOfficialChatModel.builder()
    .baseUrl("https://my-foundry.openai.azure.com/openai/v1")
    .apiKey(System.getenv("FOUNDRY_API_KEY"))
    .isMicrosoftFoundry(true)
    .microsoftFoundryDeploymentName("deepseek-r1")
    .modelName("deepseek-r1")
    .build();

// ── OpenAI-compatible local API (e.g. LM Studio, Ollama, vLLM) ───────────────
ChatModel localModel = OpenAiChatModel.builder()  // langchain4j-open-ai
    .baseUrl("http://localhost:1234/v1")
    .apiKey("not-required")
    .modelName("llama3.2")
    .build();
```

---

## 6. Reasoning Models

```java
// ── gpt-5.1 (reasoning optional, defaults to "none" when field omitted) ─────
ChatModel gpt51Medium = OpenAiChatModel.builder()
    .apiKey(System.getenv("OPENAI_API_KEY"))
    .modelName("gpt-5.1")
    .defaultRequestParameters(OpenAiChatRequestParameters.builder()
        .reasoningEffort("medium")   // low | medium | high | none
        .maxOutputTokens(16000)      // budget for reasoning tokens
        .build())
    .build();

// ── o4-mini (reasoning default "medium"; NEVER set "none") ──────────────────
ChatModel o4Mini = OpenAiChatModel.builder()
    .apiKey(System.getenv("OPENAI_API_KEY"))
    .modelName("o4-mini")
    .defaultRequestParameters(OpenAiChatRequestParameters.builder()
        .reasoningEffort("low")      // low | medium | high — API rejects "none"
        .build())
    .build();

// ── Standard model (gpt-4o) — DO NOT set reasoningEffort ────────────────────
ChatModel gpt4o = OpenAiChatModel.builder()
    .apiKey(System.getenv("OPENAI_API_KEY"))
    .modelName("gpt-4o")
    .build();   // reasoningEffort omitted → not sent → safe

// ── Spring Boot properties for reasoning ─────────────────────────────────────
// langchain4j.open-ai.chat-model.model-name=gpt-5.1
// langchain4j.open-ai.chat-model.reasoning-effort=medium

// ── Responses API (preferred for reasoning, streaming with cancellation) ─────
StreamingChatModel responsesModel = OpenAiResponsesStreamingChatModel.builder()
    .apiKey(System.getenv("OPENAI_API_KEY"))
    .modelName("gpt-5.1")
    .build();

// Per-request reasoning override
ChatRequest highReasoningRequest = ChatRequest.builder()
    .messages(UserMessage.from("Prove that sqrt(2) is irrational"))
    .parameters(OpenAiChatRequestParameters.builder()
        .reasoningEffort("high")
        .maxOutputTokens(32000)
        .build())
    .build();
responsesModel.chat(highReasoningRequest, handler);
```

| Model | `reasoningEffort` default | Supports `"none"` | Required to send |
|-------|--------------------------|-------------------|-----------------|
| `gpt-5.1` | `"none"` (omit = no reasoning) | Yes | No |
| `o1`, `o3`, `o3-mini`, `o4-mini` | `"medium"` | **No — API errors** | No |
| `gpt-4o`, `gpt-4.1` | — | Never | Never — API rejects |

---

## 7. Structured Outputs

### 7.1 AI Service return type (preferred)

```java
// LangChain4j infers JSON schema from return type
record Address(String street, String city, String country, String postalCode) {}
record Invoice(String invoiceId, Address billingAddress, double total, LocalDate date) {}

@AiService
interface InvoiceExtractor {
    @SystemMessage("Extract the invoice details precisely. Use null for missing fields.")
    Invoice extractInvoice(String documentText);
}

// Enable JSON Schema mode (required for reliable results):
ChatModel model = OpenAiChatModel.builder()
    .apiKey(System.getenv("OPENAI_API_KEY"))
    .modelName("gpt-4o-mini")
    .supportedCapabilities(Set.of(RESPONSE_FORMAT_JSON_SCHEMA))
    .build();

InvoiceExtractor extractor = AiServices.builder(InvoiceExtractor.class)
    .chatModel(model)
    .build();
```

### 7.2 Explicit ResponseFormat (low-level)

```java
ResponseFormat format = ResponseFormat.builder()
    .type(ResponseFormatType.JSON)
    .jsonSchema(JsonSchema.builder()
        .name("Invoice")
        .rootElement(JsonObjectSchema.builder()
            .addStringProperty("invoiceId", "Invoice ID in format INV-NNNN")
            .addNumberProperty("total", "Total amount in USD")
            .addStringProperty("status", "PAID, PENDING, or OVERDUE")
            .addProperty("lineItems", JsonArraySchema.builder()
                .items(JsonObjectSchema.builder()
                    .addStringProperty("sku", "Product SKU")
                    .addIntegerProperty("quantity", "Number of units")
                    .addNumberProperty("unitPrice", "Unit price in USD")
                    .required("sku", "quantity", "unitPrice")
                    .build())
                .build())
            .required("invoiceId", "total", "status", "lineItems")
            .build())
        .build())
    .build();

String json = model.chat(ChatRequest.builder()
    .messages(UserMessage.from(documentText))
    .responseFormat(format)
    .build()).aiMessage().text();
Invoice invoice = objectMapper.readValue(json, Invoice.class);
```

### 7.3 Strict JSON Schema (official SDK)

```java
// Official SDK automatically sends strict JSON schema for POJOs
ChatModel strictModel = OpenAiOfficialChatModel.builder()
    .apiKey(System.getenv("OPENAI_API_KEY"))
    .modelName("gpt-4o-mini")
    .strictJsonSchema(true)   // sends "strict": true in responseFormat
    .build();

// @AiService with strict model — AI handles schema generation + parsing
@AiService(wiringMode = EXPLICIT, chatModel = "openAiOfficialChatModel")
interface DataExtractor {
    Invoice extractInvoice(String text);
    List<Product> extractProducts(String catalog);
}
```

---

## 8. Streaming and Responses API

### 8.1 Standard Streaming (langchain4j-open-ai)

```java
// ── StreamingChatModel + handler ────────────────────────────────────────────
OpenAiStreamingChatModel streamingModel = OpenAiStreamingChatModel.builder()
    .apiKey(System.getenv("OPENAI_API_KEY"))
    .modelName("gpt-4o")
    .build();

CompletableFuture<ChatResponse> future = new CompletableFuture<>();
streamingModel.chat("Write a haiku", new StreamingChatResponseHandler() {
    @Override public void onPartialResponse(String text) { System.out.print(text); }
    @Override public void onCompleteResponse(ChatResponse r) { future.complete(r); }
    @Override public void onError(Throwable t) { future.completeExceptionally(t); }
});
future.join();

// ── Lambda shortcut ──────────────────────────────────────────────────────────
import static dev.langchain4j.model.LambdaStreamingResponseHandler.*;
streamingModel.chat("Tell me a joke",
    onPartialResponseAndError(System.out::print, Throwable::printStackTrace));
```

### 8.2 Responses API with Cancellation

```java
// ── OpenAiResponsesStreamingChatModel ───────────────────────────────────────
OpenAiResponsesStreamingChatModel responsesModel = OpenAiResponsesStreamingChatModel.builder()
    .apiKey(System.getenv("OPENAI_API_KEY"))
    .modelName("gpt-5.1")
    .build();

// With cancellation support via PartialResponseContext
AtomicBoolean cancelled = new AtomicBoolean(false);

responsesModel.chat(
    ChatRequest.builder()
        .messages(UserMessage.from("Write a long essay on climate change"))
        .parameters(OpenAiChatRequestParameters.builder()
            .reasoningEffort("medium")
            .build())
        .build(),
    new StreamingChatResponseHandler() {
        @Override
        public void onPartialResponse(String text, PartialResponseContext ctx) {
            System.out.print(text);
            if (cancelled.get()) {
                ctx.streamingHandle().cancel();   // stops streaming mid-stream
            }
        }
        @Override public void onCompleteResponse(ChatResponse r) { /* done */ }
        @Override public void onError(Throwable t) { t.printStackTrace(); }
    });

// Cancel from another thread
cancelled.set(true);
```

### 8.3 Official SDK Responses API

```java
OpenAiOfficialResponsesChatModel officialSyncResponses =
    OpenAiOfficialResponsesChatModel.builder()
        .apiKey(System.getenv("OPENAI_API_KEY"))
        .modelName("gpt-5.1")
        .build();

OpenAiOfficialResponsesStreamingChatModel officialResponses =
    OpenAiOfficialResponsesStreamingChatModel.builder()
        .apiKey(System.getenv("OPENAI_API_KEY"))
        .modelName("gpt-5.1")
        .build();

officialResponses.chat("Complex reasoning task", handler);
```

Use the official Responses models when you need blocking Responses calls, reasoning summaries, encrypted reasoning, PDF input, or Responses server tools. The non-official `OpenAiResponsesStreamingChatModel` remains useful when you need the custom REST client path.

---

## 9. Embeddings

### 9.1 Standard (langchain4j-open-ai)

```java
EmbeddingModel openAiEmbedding = OpenAiEmbeddingModel.builder()
    .apiKey(System.getenv("OPENAI_API_KEY"))
    .modelName("text-embedding-3-small")
    .dimensions(512)         // optional; reduce dimensions for cost/speed (max: 1536)
    .build();

// Embed a single text
Embedding single = openAiEmbedding.embed("Hello world").content();

// Batch embed
EmbeddingStoreIngestor ingestor = EmbeddingStoreIngestor.builder()
    .documentSplitter(DocumentSplitters.recursive(500, 50))
    .embeddingModel(openAiEmbedding)
    .embeddingStore(pgVectorStore)
    .build();
ingestor.ingest(documents);
```

Spring Boot properties:

```properties
langchain4j.open-ai.embedding-model.api-key=${OPENAI_API_KEY}
langchain4j.open-ai.embedding-model.model-name=text-embedding-3-small
langchain4j.open-ai.embedding-model.dimensions=1536
```

### 9.2 Official SDK Embedding Model

```java
EmbeddingModel officialEmbedding = OpenAiOfficialEmbeddingModel.builder()
    .apiKey(System.getenv("OPENAI_API_KEY"))
    .modelName("text-embedding-3-small")
    .build();

// Azure v1 pattern:
EmbeddingModel azureV1Embedding = OpenAiOfficialEmbeddingModel.builder()
    .baseUrl("https://my-resource.openai.azure.com/openai/v1")
    .apiKey(System.getenv("AZURE_OPENAI_API_KEY"))
    .modelName("text-embedding-3-small")
    .build();
```

---

## 10. Spring Boot Wiring

### 10.1 Full Spring Boot config (langchain4j-open-ai)

```java
@SpringBootApplication
public class App {}

// application.yml (full reference)
```

```yaml
langchain4j:
  open-ai:
    chat-model:
      api-key: ${OPENAI_API_KEY}
      model-name: gpt-4o
      temperature: 0.3
      max-tokens: 2000
      timeout: PT60S
      log-requests: false
      log-responses: false
    streaming-chat-model:
      api-key: ${OPENAI_API_KEY}
      model-name: gpt-4o
    embedding-model:
      api-key: ${OPENAI_API_KEY}
      model-name: text-embedding-3-small
      dimensions: 1536
```

```java
// AI Service — auto-wired by starter
@AiService
interface SupportAssistant {
    @SystemMessage("You are a helpful support agent.")
    String chat(@MemoryId String userId, @UserMessage String message);
}

// ChatMemoryProvider for per-user isolation
@Bean
ChatMemoryProvider chatMemoryProvider() {
    return memoryId -> TokenWindowChatMemory.builder()
        .id(memoryId)
        .maxTokens(8000, new OpenAiTokenCountEstimator("gpt-4o"))
        .build();
}
```

### 10.2 Official SDK — Manual @Bean wiring

```java
@Configuration
@RequiredArgsConstructor
public class AiConfig {

    @Value("${openai.api-key}")
    private String openAiKey;

    @Value("${openai.model:gpt-4o}")
    private String openAiModel;

    @Bean("openAiChatModel")
    ChatModel openAiChatModel() {
        return OpenAiOfficialChatModel.builder()
                .apiKey(openAiKey)
                .modelName(openAiModel)
                .strictTools(true)
                .strictJsonSchema(true)
                .build();
    }

    @Bean("openAiStreamingModel")
    StreamingChatModel openAiStreamingModel() {
        return OpenAiOfficialStreamingChatModel.builder()
                .apiKey(openAiKey)
                .modelName(openAiModel)
                .build();
    }
}

// AI Services with explicit wiring
@AiService(wiringMode = EXPLICIT, chatModel = "openAiChatModel")
interface ExtractorService {
    Invoice extractInvoice(String text);
}

@AiService(wiringMode = EXPLICIT, streamingChatModel = "openAiStreamingModel")
interface StreamingService {
    TokenStream chat(String message);
}
```

### 10.3 Spring Boot 4 wiring (Boot 4.0.5+ — `*-spring-boot4-starter` suffix)

```xml
<!-- pom.xml — Spring Boot 4 starters -->
<dependency>
    <groupId>dev.langchain4j</groupId>
    <artifactId>langchain4j-spring-boot4-starter</artifactId>
    <version>1.18.1-beta28</version>
</dependency>
<dependency>
    <groupId>dev.langchain4j</groupId>
    <artifactId>langchain4j-open-ai-spring-boot4-starter</artifactId>
    <version>1.18.1-beta28</version>
</dependency>
```

The `application.yml` key structure is identical to Boot 3 — only the starter artifact suffix changes (`-spring-boot4-starter`).
`langchain4j-open-ai-official` still has no Boot 4 starter; declare it as a manual `@Bean` using the same `OpenAiOfficialChatModel.builder()` pattern as Boot 3.

### 10.4 Multiple providers in one app

```java
@Configuration
public class MultiProviderConfig {

    // Fast / cheap model for simple tasks
    @Bean("fastModel")
    ChatModel fastModel(@Value("${openai.api-key}") String key) {
        return OpenAiChatModel.builder()
            .apiKey(key)
            .modelName("gpt-4o-mini")
            .build();
    }

    // Smart model for complex reasoning
    @Bean("smartModel")
    ChatModel smartModel(@Value("${openai.api-key}") String key) {
        return OpenAiChatModel.builder()
            .apiKey(key)
            .modelName("gpt-4o")
            .supportedCapabilities(Set.of(RESPONSE_FORMAT_JSON_SCHEMA))
            .build();
    }

    // Azure backup (classic)
    @Bean("azureModel")
    ChatModel azureModel(
            @Value("${azure.openai.endpoint}") String endpoint,
            @Value("${azure.openai.key}") String key) {
        return AzureOpenAiChatModel.builder()
            .endpoint(endpoint)
            .apiKey(key)
            .deploymentName("gpt-4o")
            .build();
    }
}

@AiService(wiringMode = EXPLICIT, chatModel = "fastModel")
interface TriageService { String triage(String input); }

@AiService(wiringMode = EXPLICIT, chatModel = "smartModel")
interface AnalysisService { Invoice analyze(String text); }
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

<!-- ── Spring Boot 4 starter (core) — requires Boot 4.0.5+ ──────────────────── -->
<dependency>
    <groupId>dev.langchain4j</groupId>
    <artifactId>langchain4j-spring-boot4-starter</artifactId>
    <version>1.18.1-beta28</version>
</dependency>

<!-- ── Option A: Custom REST client (stable, Spring Boot) ───────────────────── -->
<dependency>
    <groupId>dev.langchain4j</groupId>
    <artifactId>langchain4j-open-ai</artifactId>
    <version>1.18.1</version>
</dependency>
<!-- Spring Boot 3 -->
<dependency>
    <groupId>dev.langchain4j</groupId>
    <artifactId>langchain4j-open-ai-spring-boot-starter</artifactId>
    <version>1.18.1-beta28</version>
</dependency>
<!-- Spring Boot 4 (4.0.5+) -->
<dependency>
    <groupId>dev.langchain4j</groupId>
    <artifactId>langchain4j-open-ai-spring-boot4-starter</artifactId>
    <version>1.18.1-beta28</version>
</dependency>

<!-- ── Option B: Official OpenAI SDK wrapper (Azure v1 / GitHub / Foundry) ── -->
<!-- Bundles openai-java 4.41.0; no Spring Boot starter — use manual @Bean -->
<dependency>
    <groupId>dev.langchain4j</groupId>
    <artifactId>langchain4j-open-ai-official</artifactId>
    <version>1.18.1-beta28</version>
</dependency>
<!-- Only if using Entra ID auth (Azure v1 / Microsoft Foundry) -->
<dependency>
    <groupId>com.azure</groupId>
    <artifactId>azure-identity</artifactId>
    <version>1.15.3</version>
</dependency>

<!-- ── Option C: Azure OpenAI classic (deployment-path + api-version) ─────── -->
<dependency>
    <groupId>dev.langchain4j</groupId>
    <artifactId>langchain4j-azure-open-ai</artifactId>
    <version>1.18.1</version>
</dependency>
<!-- Spring Boot 3 -->
<dependency>
    <groupId>dev.langchain4j</groupId>
    <artifactId>langchain4j-azure-open-ai-spring-boot-starter</artifactId>
    <version>1.18.1-beta28</version>
</dependency>
<!-- Spring Boot 4 (4.0.5+) -->
<dependency>
    <groupId>dev.langchain4j</groupId>
    <artifactId>langchain4j-azure-open-ai-spring-boot4-starter</artifactId>
    <version>1.18.1-beta28</version>
</dependency>

<!-- ── Direct openai-java SDK (bypass LangChain4j model abstraction) ──────── -->
<!-- NOTE: the official wrapper bundles 4.41.0. Keep direct 4.44.0 work on a -->
<!--       separate path unless compatibility tests prove an override safe.   -->
<dependency>
    <groupId>com.openai</groupId>
    <artifactId>openai-java</artifactId>
    <version>4.44.0</version>
</dependency>

<!-- ── Observability (always include) ───────────────────────────────────────── -->
<!-- MicrometerMetricsChatModelListener — add to all ChatModel.listeners() -->
<dependency>
    <groupId>dev.langchain4j</groupId>
    <artifactId>langchain4j-micrometer</artifactId>
    <version>1.18.1-beta28</version>
</dependency>
```

**Required environment variables:**

| Variable | Used by | Value |
|----------|---------|-------|
| `OPENAI_API_KEY` | `langchain4j-open-ai`, `langchain4j-open-ai-official`, `openai-java` | OpenAI API key from platform.openai.com |
| `OPENAI_ORG_ID` | `langchain4j-open-ai`, `openai-java` | Optional: organization ID |
| `AZURE_OPENAI_ENDPOINT` | `langchain4j-azure-open-ai` | `https://name.openai.azure.com/` |
| `AZURE_OPENAI_KEY` | `langchain4j-azure-open-ai` | Azure OpenAI API key |
| `AZURE_OPENAI_API_KEY` | `langchain4j-open-ai-official` (v1) | Azure OpenAI API key for v1 endpoint |
| `GITHUB_TOKEN` | `langchain4j-open-ai-official` | GitHub PAT or Actions token |
