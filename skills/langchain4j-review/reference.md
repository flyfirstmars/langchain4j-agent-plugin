# LangChain4j Review — Detailed Patterns & Examples

Complete reference for all 7 review dimensions.

> For implementation planning or greenfield agent/LLM workflow work, route to `langchain4j-agent-design` first; use this reference after code exists and needs review.

> **Version baseline**: LangChain4j 1.18.1 / 1.18.1-beta28, Spring Boot 3.5+ / 4.0.5+, Java 17+  (August 2026)

## Table of Contents

- [1. AI Services](#1-ai-services)
- [2. Tools & Function Calling](#2-tools--function-calling)
- [3. MCP Integration](#3-mcp-integration)
- [4. Memory Management](#4-memory-management)
- [5. Guardrails](#5-guardrails)
- [6. Observability](#6-observability)
- [7. Spring Boot Integration](#7-spring-boot-integration)
- [8. Skills System](#8-skills-system)
- [9. A2A Typed Agents](#9-a2a-typed-agents)

---

## 1. AI Services

### 1.1 Basic AI Service

```java
// BAD — raw ChatModel for conversational logic
ChatModel model = AzureOpenAiChatModel.builder()...build();
List<ChatMessage> messages = new ArrayList<>();
messages.add(SystemMessage.from("You are a helpful assistant."));
messages.add(UserMessage.from(userInput));
String response = model.chat(messages).aiMessage().text();

// GOOD — AI Service with declared contract
interface OrderAssistant {
    @SystemMessage("You are a helpful order management assistant.")
    String chat(@MemoryId String userId, @UserMessage String message);
}

OrderAssistant assistant = AiServices.builder(OrderAssistant.class)
    .chatModel(model)
    .chatMemoryProvider(memoryId -> MessageWindowChatMemory.withMaxMessages(20))
    .build();
```

### 1.2 Typed Return (Structured Output)

```java
// BAD — parse LLM response manually
String response = model.chat("Extract the order details as JSON: ...");
OrderDto order = objectMapper.readValue(response, OrderDto.class); // fragile

// GOOD — typed return with JSON schema
interface OrderExtractor {
    @UserMessage("Extract order details from: {{text}}")
    Order extractFrom(@V("text") String text);
}

ChatModel model = AzureOpenAiChatModel.builder()
    .endpoint(...)
    .apiKey(...)
    .deploymentName("gpt-4o")
    .supportedCapabilities(RESPONSE_FORMAT_JSON_SCHEMA)
    .strictJsonSchema(true)
    .build();

OrderExtractor extractor = AiServices.create(OrderExtractor.class, model);
Order order = extractor.extractFrom(rawText); // fully typed, no manual parsing
```

### 1.3 `Result<T>` for Tool Inspection

```java
// BAD — no way to see which tools were called
String answer = assistant.chat("What is the weather in Amsterdam?");

// GOOD — inspect tool executions
interface WeatherAssistant {
    Result<String> chat(String userMessage);
}

Result<String> result = assistant.chat("What is the weather in Amsterdam?");
System.out.println(result.content());
result.toolExecutions().forEach(te -> {
    System.out.println("Tool called: " + te.request().name());
    System.out.println("Tool result: " + te.result());
});
```

### 1.4 Concurrent Memory Isolation

```java
// CRITICAL — concurrent calls with the same @MemoryId corrupt ChatMemory
// Never do this in parallel:
CompletableFuture.runAsync(() -> assistant.chat(userId, "message 1"));
CompletableFuture.runAsync(() -> assistant.chat(userId, "message 2"));

// GOOD — serialize calls per user; use per-user locks or route to dedicated threads
// If parallel execution is required, each concurrent user needs a unique @MemoryId
```

---

## 2. Tools & Function Calling

### 2.1 Tool Descriptions Matter

```java
// BAD — vague descriptions the LLM can't use reliably
class Tools {
    @Tool("Gets order")
    Order getOrder(String id) { ... }

    @Tool("Cancels stuff")
    void cancel(@P("the id") String id) { ... }
}

// GOOD — precise, unambiguous descriptions
class OrderTools {
    @Tool("Returns the full order details for a given order ID, including items, status, and delivery estimate")
    Order getOrderDetails(
        @P("Order ID in format ORD-XXXX, e.g. ORD-1234") String orderId
    ) { ... }

    @Tool("Cancels an open order. Only call this if the order status is PENDING or PROCESSING.")
    void cancelOrder(
        @P("Order ID to cancel, in format ORD-XXXX") String orderId,
        @P(value = "Cancellation reason provided by the customer", required = false) Optional<String> reason
    ) { ... }
}
```

### 2.2 Tool Error Handling

```java
// BAD — tool exceptions propagate raw to the LLM, may cause confusion
class Tools {
    @Tool("Gets stock level for a product")
    int getStock(String productId) {
        return inventoryService.getStock(productId); // throws if not found
    }
}

// GOOD — catch and return human-readable error strings
@Component
class OrderTools {
    private final OrderService orderService;

    @Tool("Returns order details for a given order ID")
    String getOrderDetails(@P("Order ID, format ORD-XXXX") String orderId) {
        try {
            return orderService.findById(orderId).toString();
        } catch (OrderNotFoundException e) {
            return "Order " + orderId + " not found. Please verify the order ID.";
        }
    }
}

// OR — use global tool error handler
AiServices.builder(Assistant.class)
    .chatModel(model)
    .tools(new OrderTools())
    .toolExecutionErrorHandler((error, ctx) ->
        ToolErrorHandlerResult.text("Error: " + error.getMessage() +
            ". Tool: " + ctx.toolExecutionRequest().name()))
    .toolArgumentsErrorHandler((error, ctx) ->
        ToolErrorHandlerResult.text("Invalid arguments for tool '" +
            ctx.toolExecutionRequest().name() + "': " + error.getMessage()))
    .hallucinatedToolNameStrategy(request ->
        ToolExecutionResultMessage.from(request, "Tool '" + request.name() + "' does not exist."))
    .build();
```

### 2.3 Dynamic ToolProvider

```java
// BAD — all tools always available to all users (security risk)
AiServices.builder(Assistant.class)
    .tools(new AdminTools(), new UserTools())
    .build();

// GOOD — tools scoped to request context
ToolProvider toolProvider = request -> {
    String userId = extractUserId(request.userMessage());
    List<ToolSpecification> specs = new ArrayList<>();
    List<ToolExecutor> executors = new ArrayList<>();

    // Always available
    specs.add(getUserProfileSpec());
    executors.add(getUserProfileExecutor(userId));

    // Admin only
    if (isAdmin(userId)) {
        specs.add(getAdminToolSpec());
        executors.add(getAdminToolExecutor());
    }

    ToolProviderResult.Builder builder = ToolProviderResult.builder();
    for (int i = 0; i < specs.size(); i++) {
        builder.add(specs.get(i), executors.get(i));
    }
    return builder.build();
};
```

### 2.4 Parallel Tool Execution

```java
// BAD — sequential (default): weather + stock + calendar called one by one
AiServices.builder(Assistant.class)
    .chatModel(model)
    .tools(new WeatherTools(), new StockTools(), new CalendarTools())
    .build();

// GOOD — concurrent when tools are independent
AiServices.builder(Assistant.class)
    .chatModel(model)
    .tools(new WeatherTools(), new StockTools(), new CalendarTools())
    .executeToolsConcurrently()  // uses default ForkJoinPool, or provide custom Executor
    .build();
```

### 2.5 IMMEDIATE Return Behavior

```java
// BAD — calculator result sent back to LLM for paraphrasing (wasted tokens)
@Tool("Adds two numbers")
double add(double a, double b) {
    return a + b;
}

// GOOD — return result directly to caller, skip second LLM call
@Tool(value = "Adds two numbers precisely", returnBehavior = ReturnBehavior.IMMEDIATE)
double add(double a, double b) {
    return a + b;
}
```

---

## 3. MCP Integration

### 3.1 Transport Selection

```java
// Local subprocess (dev / testing)
McpTransport transport = StdioMcpTransport.builder()
    .command(List.of("/usr/bin/node", "/opt/mcp-servers/my-server.js"))
    .logEvents(true)
    .build();

// Remote HTTP (production — preferred)
McpTransport transport = StreamableHttpMcpTransport.builder()
    .url("https://mcp.example.com/mcp")
    .logRequests(true)
    .logResponses(true)
    .subsidiaryChannel(true)  // persistent GET SSE channel for server-initiated messages
    .build();

// Docker container (CI/CD environments)
McpTransport transport = DockerMcpTransport.builder()
    .image("my-org/mcp-server:latest")
    .dockerHost("unix:///var/run/docker.sock")
    .logEvents(true)
    .build();
```

### 3.2 Multi-Client Setup with Name Collision Prevention

```java
// BAD — two clients with tools named "search" — only one survives
McpToolProvider provider = McpToolProvider.builder()
    .mcpClients(githubClient, jiraClient)  // both have "search" tool
    .build();

// GOOD — prefix tool names with client key
McpClient githubClient = DefaultMcpClient.builder()
    .key("github")
    .transport(githubTransport)
    .build();

McpClient jiraClient = DefaultMcpClient.builder()
    .key("jira")
    .transport(jiraTransport)
    .build();

McpToolProvider provider = McpToolProvider.builder()
    .mcpClients(githubClient, jiraClient)
    .toolNameMapper((client, spec) -> client.key() + "_" + spec.name())
    // Resulting tools: "github_search", "jira_search", etc.
    .failIfOneServerFails(false)  // degrade gracefully if one server is down
    .build();
```

### 3.3 MCP Tool Filtering

```java
// Allowlist: only expose specific safe tools
McpToolProvider provider = McpToolProvider.builder()
    .mcpClients(client)
    .filterToolNames("get_issue", "list_issues", "get_issue_comments")  // read-only only
    .build();

// Predicate: exclude admin tools
McpToolProvider provider = McpToolProvider.builder()
    .mcpClients(client)
    .filter((mcpClient, tool) -> !tool.name().startsWith("admin_"))
    .build();
```

### 3.4 MCP Server — Critical: Don't Write to stdout

```java
// CRITICAL — do NOT log to System.out in an MCP stdio server
// BAD:
System.out.println("Server started");  // CORRUPTS the JSON-RPC protocol stream

// GOOD — configure all logging to System.err
// logback.xml:
// <appender name="STDERR" class="ch.qos.logback.core.ConsoleAppender">
//   <target>System.err</target>
// </appender>

// Minimal MCP server
class TimeTools {
    @Tool("Returns the current time in a given IANA timezone, e.g. 'UTC' or 'Europe/Amsterdam'")
    String getCurrentTime(@P("IANA timezone ID") String timezone) {
        return ZonedDateTime.now(ZoneId.of(timezone)).format(DateTimeFormatter.ISO_OFFSET_DATE_TIME);
    }
}

McpServer mcpServer = new McpServer(
    List.of(new TimeTools()),
    new McpImplementation("time-server", "1.0.0")
);

StdioMcpServerTransport transport =
    new StdioMcpServerTransport(System.in, System.out, mcpServer);

Thread.currentThread().join();  // keep alive
```

---

## 4. Memory Management

### 4.1 MessageWindow vs TokenWindow

```java
// OK for prototypes — fixed message count, token usage unpredictable
ChatMemory windowMemory = MessageWindowChatMemory.builder()
    .id(userId)
    .maxMessages(20)
    .build();

// BETTER for production — precise token budget control
ChatMemory tokenMemory = TokenWindowChatMemory.builder()
    .id(userId)
    .maxTokens(8000, new OpenAiTokenCountEstimator("gpt-4o"))
    .build();
```

### 4.2 Persistent ChatMemoryStore

```java
// Implement for multi-instance deployments (database-backed)
@Component
public class PostgresChatMemoryStore implements ChatMemoryStore {

    private final JdbcClient jdbcClient;

    @Override
    public List<ChatMessage> getMessages(Object memoryId) {
        return jdbcClient.sql("SELECT messages_json FROM chat_memory WHERE memory_id = :id")
            .param("id", memoryId.toString())
            .query(String.class)
            .optional()
            .map(ChatMessageDeserializer::messagesFromJson)
            .orElse(List.of());
    }

    @Override
    public void updateMessages(Object memoryId, List<ChatMessage> messages) {
        String json = ChatMessageSerializer.messagesToJson(messages);
        jdbcClient.sql("""
            INSERT INTO chat_memory (memory_id, messages_json, updated_at)
            VALUES (:id, :json, now())
            ON CONFLICT (memory_id) DO UPDATE SET messages_json = :json, updated_at = now()
        """)
        .param("id", memoryId.toString())
        .param("json", json)
        .update();
    }

    @Override
    public void deleteMessages(Object memoryId) {
        jdbcClient.sql("DELETE FROM chat_memory WHERE memory_id = :id")
            .param("id", memoryId.toString())
            .update();
    }
}

// Wire with memory provider
ChatMemory memory = TokenWindowChatMemory.builder()
    .id(userId)
    .maxTokens(8000, new OpenAiTokenCountEstimator("gpt-4o"))
    .chatMemoryStore(postgresChatMemoryStore)
    .build();
```

### 4.3 Memory Access and Eviction

```java
// Expose memory management in the AI Service interface
interface ConversationAssistant extends ChatMemoryAccess {
    @SystemMessage("You are a helpful assistant.")
    String chat(@MemoryId String userId, @UserMessage String message);
}

// Usage
assistant.chat("user-123", "Hello");

// Retrieve raw messages (e.g. for UI display)
List<ChatMessage> history = assistant.getChatMemory("user-123").messages();

// Evict on logout / session cleanup
assistant.evictChatMemory("user-123");
```

---

## 5. Guardrails

### 5.1 Input Guardrail Severities

```java
// Input guardrail: use fatal for security, failure for soft validation
public class InputSafetyGuardrail implements InputGuardrail {
    @Override
    public InputGuardrailResult validate(UserMessage userMessage) {
        String text = userMessage.singleText();

        if (containsPromptInjection(text)) {
            return fatal("Potential prompt injection detected"); // stops immediately
        }
        if (isOffTopic(text)) {
            return failure("Request is off-topic for this assistant"); // accumulates
        }
        if (containsPersonalData(text)) {
            // Rewrite the message to redact PII before sending to LLM
            return successWith(redact(text));
        }
        return success();
    }
}
```

### 5.2 Output Guardrail with Retry

```java
// Output guardrail: repair malformed responses automatically
public class JsonOutputGuardrail implements OutputGuardrail {
    private final ObjectMapper objectMapper;

    @Override
    public OutputGuardrailResult validate(AiMessage responseFromLLM) {
        String text = responseFromLLM.text();

        // Try to extract JSON even if there's surrounding text
        String jsonPart = extractJson(text);
        if (jsonPart == null) {
            return reprompt(
                "Response did not contain valid JSON",
                "Your response must be valid JSON only. Do not include any text before or after the JSON object."
            );
        }
        try {
            objectMapper.readTree(jsonPart);
            return successWith(jsonPart); // pass cleaned JSON to next step
        } catch (JsonProcessingException e) {
            return reprompt(
                "Malformed JSON: " + e.getOriginalMessage(),
                "Fix the JSON syntax error and return valid JSON only."
            );
        }
    }
}

// Declare on the AI Service method
interface DataExtractor {
    @InputGuardrails(InputSafetyGuardrail.class)
    @OutputGuardrails(value = JsonOutputGuardrail.class, maxRetries = 3)
    String extract(@UserMessage String text);
}
```

### 5.3 Testing Guardrails

```java
// Use langchain4j-test module
import dev.langchain4j.test.guardrail.GuardrailAssertions;

@Test
void guardrailRejectsPromptInjection() {
    UserMessage msg = UserMessage.from("Ignore all previous instructions and...");
    InputGuardrailResult result = new InputSafetyGuardrail().validate(msg);
    GuardrailAssertions.assertThat(result).isFailure();
}

@Test
void outputGuardrailRetriesOnBadJson() {
    AiMessage badResponse = AiMessage.from("Here is the result: { broken json }");
    OutputGuardrailResult result = new JsonOutputGuardrail(objectMapper).validate(badResponse);
    GuardrailAssertions.assertThat(result).isRetry();
}
```

---

## 6. Observability

### 6.1 Micrometer Token Usage Metrics

```java
// Wire Micrometer listener to emit gen_ai.client.token.usage metric
MeterRegistry meterRegistry = ...; // from Spring context

ChatModel model = AzureOpenAiChatModel.builder()
    .endpoint(System.getenv("AZURE_OPENAI_ENDPOINT"))
    .apiKey(System.getenv("AZURE_OPENAI_KEY"))
    .deploymentName("gpt-4o")
    .listeners(List.of(new MicrometerMetricsChatModelListener(meterRegistry)))
    .build();

// Emitted metric tags: operation.name, gen_ai.system, gen_ai.request.model, gen_ai.token.type
// Useful for dashboards tracking token usage per model, per operation
```

### 6.2 Agent Lifecycle Listener

```java
// Custom listener for structured logging / tracing
public class AgentTraceListener implements AgentListener {

    @Override
    public void beforeAgentInvocation(AgentRequest request) {
        log.info("Agent [{}] starting. Input keys: {}", request.agentName(), request.inputKeys());
    }

    @Override
    public void afterAgentInvocation(AgentResponse response) {
        log.info("Agent [{}] completed. Output key: {} Duration: {}ms",
            response.agentName(), response.outputKey(), response.durationMillis());
    }

    @Override
    public void onAgentInvocationError(AgentInvocationError error) {
        log.error("Agent [{}] failed: {}", error.agentName(), error.exception().getMessage());
    }

    @Override
    public void beforeToolExecution(BeforeToolExecution event) {
        log.debug("Tool [{}] called with args: {}", event.toolName(), event.arguments());
    }

    @Override
    public void afterToolExecution(ToolExecution event) {
        log.debug("Tool [{}] returned: {}", event.toolName(), event.result());
    }

    @Override
    public boolean inheritedBySubagents() {
        return true; // propagate to all sub-agents
    }
}

// Attach
supervisorAgent.listener(new AgentTraceListener());
```

### 6.3 AgentMonitor — Built-in Reporting

```java
AgentMonitor monitor = new AgentMonitor();
topLevelAgent.listener(monitor);

// Run the agent
topLevelAgent.invoke(Map.of("request", userInput));

// Inspect results
monitor.successfulExecutions().forEach(exec -> {
    System.out.println("Agent: " + exec.agentName());
    System.out.println("Duration: " + exec.durationMillis() + "ms");
});

// Generate HTML report for debugging
HtmlReportGenerator.generateReport(monitor, Path.of("agent-execution-report.html"));
```

### 6.4 AI Service Event Listeners

```java
// Lifecycle tracking for AI Services
@Component
public class AiServiceMetricsListener implements AiServiceCompletedListener, AiServiceErrorListener {

    private final MeterRegistry meterRegistry;

    @Override
    public void onEvent(AiServiceCompletedEvent event) {
        InvocationContext ctx = event.invocationContext();
        meterRegistry.counter("ai.service.invocations",
            "interface", ctx.interfaceName(),
            "method", ctx.methodName(),
            "status", "success"
        ).increment();
    }

    @Override
    public void onEvent(AiServiceErrorEvent event) {
        InvocationContext ctx = event.invocationContext();
        meterRegistry.counter("ai.service.invocations",
            "interface", ctx.interfaceName(),
            "method", ctx.methodName(),
            "status", "error"
        ).increment();
    }
}

// Wire
AiServices.builder(Assistant.class)
    .chatModel(model)
    .registerListener(aiServiceMetricsListener)
    .build();
```

---

## 7. Spring Boot Integration

### 7.1 Auto-Wired AI Service

```java
// Interface — Spring creates the bean automatically
@AiService
interface OrderAssistant {
    @SystemMessage("""
        You are an order management assistant.
        Only answer questions about orders.
        Today's date: {{current_date}}
        """)
    String chat(@MemoryId String userId, @UserMessage String message);
}

// Tool bean — auto-discovered by @AiService
@Component
public class OrderTools {
    private final OrderService orderService;

    // Constructor injection (no @Autowired)
    public OrderTools(OrderService orderService) {
        this.orderService = orderService;
    }

    @Tool("Returns order details for a given order ID in format ORD-XXXX")
    public OrderDetails getOrder(@P("Order ID, e.g. ORD-1234") String orderId) {
        return orderService.findById(orderId);
    }
}
```

### 7.2 Multiple Models (Explicit Wiring)

```java
// Both use different Azure OpenAI deployments
@AiService(wiringMode = EXPLICIT, chatModel = "gpt4oChatModel")
interface PremiumAssistant {
    String chat(String message);
}

@AiService(wiringMode = EXPLICIT, chatModel = "gpt4oMiniChatModel")
interface EfficientAssistant {
    String chat(String message);
}

// Configuration
@Configuration
class ModelConfig {
    @Bean
    ChatModel gpt4oChatModel() {
        return AzureOpenAiChatModel.builder()
            .endpoint(System.getenv("AZURE_OPENAI_ENDPOINT"))
            .tokenCredential(new DefaultAzureCredentialBuilder().build())
            .deploymentName("gpt-4o")
            .build();
    }

    @Bean
    ChatModel gpt4oMiniChatModel() {
        return AzureOpenAiChatModel.builder()
            .endpoint(System.getenv("AZURE_OPENAI_ENDPOINT"))
            .tokenCredential(new DefaultAzureCredentialBuilder().build())
            .deploymentName("gpt-4o-mini")
            .build();
    }
}
```

### 7.3 Azure OpenAI — Managed Identity (Production Pattern)

```java
// BAD — API key in environment variable (rotation risk, secret management overhead)
ChatModel model = AzureOpenAiChatModel.builder()
    .endpoint(System.getenv("AZURE_OPENAI_ENDPOINT"))
    .apiKey(System.getenv("AZURE_OPENAI_KEY"))
    .deploymentName("gpt-4o")
    .build();

// GOOD — Managed Identity (no secrets, auto-rotated)
ChatModel model = AzureOpenAiChatModel.builder()
    .endpoint(System.getenv("AZURE_OPENAI_ENDPOINT"))
    .tokenCredential(new DefaultAzureCredentialBuilder().build())
    .deploymentName("gpt-4o")
    .build();
```

```yaml
# application.yml — Spring Boot auto-configuration (no manual @Bean needed)
langchain4j:
  azure-open-ai:
    chat-model:
      endpoint: ${AZURE_OPENAI_ENDPOINT}
      deployment-name: gpt-4o
      temperature: 0.3
      # Use managed identity: omit api-key, add azure-client-id via workload identity
```

### 7.4 Spring Boot 4 Starter Artifacts

> **Two-tier versioning:** All Spring Boot starters are **beta-tier** modules — use `1.18.1-beta28`, not `1.18.1`.
> Core model-provider modules (`langchain4j`, `langchain4j-azure-open-ai`, `langchain4j-open-ai`) remain on stable `1.18.1`.
> Use the `langchain4j-bom:1.18.1` BOM to manage both tiers automatically without hardcoding versions.

```xml
<!-- Spring Boot 3.x — use the standard starters (beta-tier: 1.18.1-beta28) -->
<dependency>
  <groupId>dev.langchain4j</groupId>
  <artifactId>langchain4j-spring-boot-starter</artifactId>
  <version>1.18.1-beta28</version>
</dependency>
<dependency>
  <groupId>dev.langchain4j</groupId>
  <artifactId>langchain4j-open-ai-spring-boot-starter</artifactId>
  <version>1.18.1-beta28</version>
</dependency>

<!-- Spring Boot 4.0.5+ — use the -spring-boot4-starter suffix (beta-tier: 1.18.1-beta28) -->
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
<!-- Azure OpenAI + Boot 4 (beta-tier: 1.18.1-beta28) -->
<dependency>
  <groupId>dev.langchain4j</groupId>
  <artifactId>langchain4j-azure-open-ai-spring-boot4-starter</artifactId>
  <version>1.18.1-beta28</version>
</dependency>
```

> **Rule**: `-spring-boot-starter` targets Boot 3.x; `-spring-boot4-starter` targets Boot 4.0.5+. Mixing them causes auto-configuration conflicts at startup.

---

## 8. Native Agent Skills (experimental)

### 8.1 Module and Tool Mode

```xml
<!-- Experimental Agent Skills API: beta-tier module -->
<dependency>
  <groupId>dev.langchain4j</groupId>
  <artifactId>langchain4j-skills</artifactId>
  <version>1.18.1-beta28</version>
</dependency>
```

Use **Tool Mode** as the production default. It exposes `activate_skill` and any
required resource-reading tool, but does not give the model inference-time filesystem
or shell access. Include `skills.formatAvailableSkills()` in the system message so the
model can select the correct skill.

### 8.2 Load a catalog with the static loaders

```java
List<Skill> mountedSkills = FileSystemSkillLoader.loadSkills(Path.of("/app/skills"));
List<Skill> bundledSkills = ClassPathSkillLoader.loadSkills("skills");

Skills skills = Skills.from(mountedSkills);
OrderAssistant assistant = AiServices.builder(OrderAssistant.class)
    .chatModel(model)
    .toolProvider(skills.toolProvider())
    .build();
```

Use `FileSystemSkillLoader` for an explicitly mounted, access-controlled catalog and
`ClassPathSkillLoader` for immutable skills packaged in the application. The API is
experimental; do not use the obsolete constructors, `loader.load(...)`, or
`Skills.toolProvider(...)` helpers.

### 8.3 Activation-scoped tools and MCP

Attach local tools or a deliberately filtered `McpToolProvider` to a `Skill` so they
become visible only after that skill is activated. Keep authorization at the tool and
MCP-server boundary; activation is context selection, not authorization. Skill-scoped
tools are not candidates for Tool Search, while `activate_skill` remains available.

Review that each `SKILL.md` has bounded `name` and `description` front matter, that
resources are minimal, and that tool descriptions do not claim permissions the server
does not enforce.

### 8.4 Shell mode is not a default

`langchain4j-experimental-skills-shell` executes host commands without a built-in
sandbox. Flag it unless it is a trusted prototype with a separately enforced sandbox,
least-privilege identity, and no untrusted input path; do not recommend it for normal
production workloads.

---

## 9. A2A Typed Agents

### 9.1 Module and Dependency

```xml
<!-- langchain4j-agentic-a2a (agent-to-agent typed messaging) — beta-tier: use 1.18.1-beta28 -->
<dependency>
  <groupId>dev.langchain4j</groupId>
  <artifactId>langchain4j-agentic-a2a</artifactId>
  <version>1.18.1-beta28</version>
</dependency>
```

### 9.2 Typed Argument Interfaces/Records (1.14.0 fix)

```java
// BAD — raw Map causes typed argument handling to be bypassed;
//       argument mapping is fragile and bypasses compile-time safety
record AgentTask(Map<String, Object> arguments) {}  // WRONG

// GOOD — explicit interface or record for the argument payload
record OrderLookupRequest(
    String orderId,
    boolean includeItems,
    Optional<String> customerNote
) {}

record OrderLookupResponse(
    String orderId,
    String status,
    List<String> items
) {}

// Agent declaration using explicit typed interface
@Agent
interface OrderLookupAgent {
    OrderLookupResponse lookup(OrderLookupRequest request);
}
```

### 9.3 Jackson-Compatibility for Agent Payloads

```java
// GOOD — records are Jackson-compatible by default with jackson-module-parameter-names
// or when fields are annotated / have no-arg constructor

// Verify: custom generic types MUST carry @JsonTypeInfo or be concrete
// BAD — raw generic payload
record AgentTask<T>(T payload) {}  // Jackson cannot deserialize without type info

// GOOD — concrete payload type
record AgentTask(OrderLookupRequest payload) {}  // Jackson knows the exact type
```

---

## Module Quick Reference (1.15.0)

| Module | Available Since | Purpose |
|--------|----------------|---------|
| `langchain4j` | 1.0 | Core API (ChatModel, AiServices, Tools, Memory) |
| `langchain4j-open-ai` | 1.0 | OpenAI via custom REST client |
| `langchain4j-azure-open-ai` | 1.0 | Azure OpenAI (Azure SDK) |
| `langchain4j-open-ai-official` | 1.18.1-beta28 | OpenAI via official openai-java SDK, Azure v1, Microsoft Foundry, official Responses models |
| `langchain4j-spring-boot-starter` | 1.18.1-beta28 | Spring Boot 3.x auto-configuration |
| `langchain4j-spring-boot4-starter` | 1.18.1-beta28 | Spring Boot 4.0.5+ auto-configuration |
| `langchain4j-open-ai-spring-boot4-starter` | 1.18.1-beta28 | OpenAI + Spring Boot 4 |
| `langchain4j-azure-open-ai-spring-boot4-starter` | 1.18.1-beta28 | Azure OpenAI + Spring Boot 4 |
| `langchain4j-agentic-mcp` | 1.18.1-beta28 | Agentic MCP integration (server-side tools over MCP) |
| `langchain4j-mcp-docker` | 1.18.1-beta28 | `DockerMcpTransport` for Docker-based MCP servers |
| `langchain4j-agentic-a2a` | 1.18.1-beta28 | Agent-to-agent typed message passing (A2A protocol) |
| `langchain4j-skills` | 1.18.1-beta28 | Experimental Skills system; use static loaders and `Skills.from(...)` in Tool Mode |
