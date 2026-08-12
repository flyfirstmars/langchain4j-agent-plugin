# LangChain4j MCP Client Review — Detailed Rules & Examples

Complete reference for all **8** review dimensions with good/bad code patterns.

> **Version baseline**: LangChain4j `1.18.1` / `1.18.1-beta28`, MCP protocol `2025-11-25`, Java 17+

---

## Table of Contents

- [1. Transport Selection & Configuration](#1-transport-selection--configuration)
- [2. Client Lifecycle & Builder](#2-client-lifecycle--builder)
- [3. Tool Execution Chain (structuredContent vs content)](#3-tool-execution-chain-structuredcontent-vs-content)
- [4. McpToolProvider Configuration](#4-mcptoolprovider-configuration)
- [5. Resources & Prompts](#5-resources--prompts)
- [6. Error Handling](#6-error-handling)
- [7. Observability](#7-observability)
- [8. Protocol Compliance](#8-protocol-compliance)
- [Anti-Patterns Reference Table](#anti-patterns-reference-table)

---

## 1. Transport Selection & Configuration

### 1.1 Transport Choice

```java
// BAD — deprecated transport, uses OkHttp/SSE, will be removed
McpTransport transport = HttpMcpTransport.builder()
        .sseUrl("http://localhost:3001/sse")
        .timeout(Duration.ofSeconds(60))
        .build();

// GOOD — recommended transport for remote servers
McpTransport transport = StreamableHttpMcpTransport.builder()
        .url("http://localhost:3001/mcp")
        .subsidiaryChannel(true)
        .build();
```

### 1.2 Subsidiary Channel for Server-Initiated Messages

```java
// BAD — no subsidiary channel; server cannot push tool list changes or log messages
McpTransport transport = StreamableHttpMcpTransport.builder()
        .url("http://localhost:3001/mcp")
        .build();

// GOOD — enable subsidiary SSE channel for notifications
McpTransport transport = StreamableHttpMcpTransport.builder()
        .url("http://localhost:3001/mcp")
        .subsidiaryChannel(true)
        .build();
```

Without the subsidiary channel, the server has no way to push `notifications/tools/list_changed` or `notifications/message` (log messages) asynchronously to the client. The client would only receive responses to its own requests.

### 1.3 Dynamic Auth Headers

```java
// BAD — static headers; token will expire and all calls will fail
McpTransport transport = StreamableHttpMcpTransport.builder()
        .url("https://mcp.example.com/mcp")
        .customHeaders(Map.of("Authorization", "Bearer " + getToken()))
        .build();

// GOOD — per-call dynamic headers via McpHeadersSupplier
McpTransport transport = StreamableHttpMcpTransport.builder()
        .url("https://mcp.example.com/mcp")
        .customHeaders((McpHeadersSupplier) context -> {
            Map<String, String> headers = new HashMap<>();
            headers.put("Authorization", "Bearer " + tokenProvider.getAccessToken());
            return headers;
        })
        .build();
```

`McpHeadersSupplier` is called before every HTTP request, so token rotation is handled transparently.

### 1.4 TLS Configuration

```java
// BAD — no TLS for production remote server
McpTransport transport = StreamableHttpMcpTransport.builder()
        .url("http://production-mcp.internal:3001/mcp")
        .build();

// GOOD — TLS with custom context
SSLContext sslContext = SSLContext.getInstance("TLS");
sslContext.init(keyManagers, trustManagers, new SecureRandom());

McpTransport transport = StreamableHttpMcpTransport.builder()
        .url("https://production-mcp.internal:3001/mcp")
        .sslContext(sslContext)
        .build();
```

### 1.5 Stdio Transport Logging Caveat

```java
// BAD — MCP server writes to System.out (corrupts JSON-RPC stream)
// In MCP server code:
System.out.println("Processing request...");  // BREAKS the protocol

// GOOD — MCP server writes to System.err
System.err.println("Processing request...");  // Safe for debugging
// Or use SLF4J configured to write to stderr
```

### 1.6 WebSocket Transport Scope

```java
// BAD — using WebSocket transport with a non-Quarkus server (compatibility not guaranteed)
McpTransport transport = WebSocketMcpTransport.builder()
        .url("ws://fastmcp-server:8080/ws")
        .build();

// GOOD — WebSocket only for Quarkus MCP Server
McpTransport transport = WebSocketMcpTransport.builder()
        .url("ws://quarkus-mcp-server:8080/mcp/ws")
        .build();

// GOOD — for non-Quarkus servers, use Streamable HTTP
McpTransport transport = StreamableHttpMcpTransport.builder()
        .url("http://fastmcp-server:8080/mcp")
        .build();
```

### 1.7 Traffic Logging in Production

```java
// BAD — traffic logging in production (tool arguments may contain PII/secrets)
McpTransport transport = StreamableHttpMcpTransport.builder()
        .url("https://mcp.example.com/mcp")
        .logRequests(true)
        .logResponses(true)
        .build();

// GOOD — traffic logging off in production, on for development
McpTransport transport = StreamableHttpMcpTransport.builder()
        .url(mcpUrl)
        .logRequests(isDevelopment)
        .logResponses(isDevelopment)
        .build();
```

---

## 2. Client Lifecycle & Builder

### 2.1 Client Key

```java
// BAD — no key set; defaults to random UUID
McpClient mcpClient = DefaultMcpClient.builder()
        .transport(transport)
        .build();

// GOOD — meaningful key for filtering, logging, and resource access
McpClient mcpClient = DefaultMcpClient.builder()
        .transport(transport)
        .key("weather-service")
        .build();
```

The key is used by `McpToolProvider.filter()`, `toolNameMapper()`, and the synthetic `get_resource` tool (`mcpServer` argument).

### 2.2 Timeout Configuration

```java
// BAD — zero timeout disables timeout entirely; hung server blocks forever
McpClient mcpClient = DefaultMcpClient.builder()
        .transport(transport)
        .toolExecutionTimeout(Duration.ZERO)
        .build();

// BAD — extremely short timeout; complex tools may legitimately take longer
McpClient mcpClient = DefaultMcpClient.builder()
        .transport(transport)
        .toolExecutionTimeout(Duration.ofSeconds(2))
        .build();

// GOOD — reasonable timeout (default 60s is sensible for most cases)
McpClient mcpClient = DefaultMcpClient.builder()
        .transport(transport)
        .key("weather-service")
        .toolExecutionTimeout(Duration.ofSeconds(30))
        .toolExecutionTimeoutErrorMessage("Weather service timed out after 30s")
        .build();
```

### 2.3 Closing the Client

```java
// BAD — client never closed; leaks subprocess/connections
McpClient mcpClient = DefaultMcpClient.builder()
        .transport(transport)
        .build();
// ... use and forget

// GOOD — try-with-resources
try (McpClient mcpClient = DefaultMcpClient.builder()
        .transport(transport)
        .key("weather-service")
        .build()) {
    // ... use mcpClient
}

// GOOD — Spring Boot lifecycle management
@Configuration
class McpConfig {
    @Bean(destroyMethod = "close")
    McpClient weatherMcpClient() {
        return DefaultMcpClient.builder()
                .transport(weatherTransport())
                .key("weather-service")
                .build();
    }
}
```

### 2.4 Tool List Caching

```java
// BAD — cache enabled but server changes tools without sending notifications
McpClient mcpClient = DefaultMcpClient.builder()
        .transport(transport)
        .cacheToolList(true)  // default, but server doesn't send notifications/tools/list_changed
        .build();

// GOOD — disable cache when tools change dynamically
McpClient mcpClient = DefaultMcpClient.builder()
        .transport(transport)
        .key("dynamic-tools-server")
        .cacheToolList(false)
        .build();

// GOOD — keep cache but manually evict when needed
McpClient mcpClient = DefaultMcpClient.builder()
        .transport(transport)
        .key("semi-dynamic-server")
        .cacheToolList(true)
        .build();
// After deployment or config change:
((DefaultMcpClient) mcpClient).evictToolListCache();
```

### 2.5 Health Checks

```java
// GOOD — health checks enabled (default) with custom interval
McpClient mcpClient = DefaultMcpClient.builder()
        .transport(transport)
        .key("critical-service")
        .autoHealthCheck(true)
        .autoHealthCheckInterval(Duration.ofSeconds(15))
        .pingTimeout(Duration.ofSeconds(5))
        .build();

// GOOD — disable for short-lived, one-shot clients
McpClient mcpClient = DefaultMcpClient.builder()
        .transport(transport)
        .key("one-shot")
        .autoHealthCheck(false)
        .build();
```

Health checks send a `ping` request and expect a `pong` within `pingTimeout`. On failure, the client attempts reconnection via re-initialization.

---

## 3. Tool Execution Chain (structuredContent vs content)

### 3.1 Understanding the Extraction Precedence

The `ToolExecutionHelper.extractResult()` method determines what the LLM sees:

```java
// Path A: structuredContent takes precedence (content is IGNORED)
// Server returns:
{
  "result": {
    "content": [{"type": "text", "text": "Weather: 18°C, cloudy"}],
    "structuredContent": {"temp": 18.0, "conditions": "cloudy", "city": "Amsterdam"}
  }
}
// LLM receives: {"temp":18.0,"conditions":"cloudy","city":"Amsterdam"}
// The human-readable "Weather: 18°C, cloudy" is discarded

// Path B: content-only fallback
// Server returns:
{
  "result": {
    "content": [
      {"type": "text", "text": "Weather: 18°C, cloudy"},
      {"type": "text", "text": "Humidity: 72%"}
    ]
  }
}
// LLM receives: "Weather: 18°C, cloudy\nHumidity: 72%"
```

### 3.2 Controlling What the LLM Sees — Strategy A: Server-Side

```java
// If you want the LLM to see a human-readable summary, don't return structuredContent
// On the MCP server side:

// BAD — LLM receives raw JSON instead of readable summary
@Tool("get_weather")
ToolResult getWeather(String city) {
    WeatherData data = weatherApi.get(city);
    return ToolResult.builder()
        .content(List.of(TextContent.of("Weather in " + city + ": " + data.summary())))
        .structuredContent(Map.of("temp", data.temp(), "humidity", data.humidity()))
        .build();
    // LLM sees: {"temp":18.0,"humidity":72} — content is thrown away
}

// GOOD — omit structuredContent to let content reach the LLM
@Tool("get_weather")
ToolResult getWeather(String city) {
    WeatherData data = weatherApi.get(city);
    return ToolResult.builder()
        .content(List.of(TextContent.of("Weather in " + city + ": " + data.summary())))
        .build();
    // LLM sees: "Weather in Amsterdam: 18°C, partly cloudy"
}
```

### 3.3 Controlling What the LLM Sees — Strategy B: toolWrapper

```java
// Intercept at the McpToolProvider level to transform what the LLM sees
McpToolProvider.builder()
    .mcpClients(mcpClient)
    .toolWrapper(originalExecutor -> new ToolExecutor() {
        @Override
        public String execute(ToolExecutionRequest request, Object memoryId) {
            String structuredJson = originalExecutor.execute(request, memoryId);
            return summarizeForLlm(structuredJson);
        }

        @Override
        public ToolExecutionResult executeWithContext(
                ToolExecutionRequest request, InvocationContext ctx) {
            ToolExecutionResult result = originalExecutor.executeWithContext(request, ctx);
            return ToolExecutionResult.builder()
                    .result(result.result())
                    .resultText(summarizeForLlm(result.resultText()))
                    .isError(result.isError())
                    .attributes(result.attributes())
                    .build();
        }
    })
    .build();
```

### 3.4 Controlling What the LLM Sees — Strategy C: Low-Level API

```java
// Bypass McpToolProvider; call McpClient directly and build custom messages
ToolExecutionResult result = mcpClient.executeTool(request);

// Use result.result() (parsed Object) for programmatic processing
Object structured = result.result();  // Map/List/primitives or null
processForSse(structured);

// Build custom message for the LLM with exactly the text you want
ToolExecutionResultMessage msg = ToolExecutionResultMessage.builder()
        .id(request.id())
        .toolName(request.name())
        .text("Short summary for the LLM")
        .isError(result.isError())
        .build();
```

### 3.5 Non-Text Content Blocks

```java
// BAD — server returns image content block; LangChain4j throws RuntimeException
// Server returns:
{
  "result": {
    "content": [
      {"type": "image", "data": "base64...", "mimeType": "image/png"}
    ]
  }
}
// extractSuccessfulResult() throws: "Unsupported content type: image"

// GOOD — ensure MCP tools return type: "text" content blocks
// Or use structuredContent with a Base64 field if images must be passed
```

### 3.6 Large structuredContent Payloads

```java
// BAD — entire large JSON object sent as tool result text to LLM (wastes tokens)
// Server returns structuredContent with 500 products:
{
  "result": {
    "structuredContent": {
      "products": [ /* 500 items with all fields */ ],
      "total": 500,
      "page": 1
    }
  }
}
// resultText() = huge JSON string → consumes thousands of tokens

// GOOD — intercept with toolWrapper to summarize
McpToolProvider.builder()
    .mcpClients(mcpClient)
    .toolWrapper(executor -> (request, memoryId) -> {
        String raw = executor.execute(request, memoryId);
        if (request.name().equals("search_products")) {
            return summarizeProductSearch(raw);  // "Found 500 products. Top 5: ..."
        }
        return raw;
    })
    .build();
```

### 3.7 result() Null Check

```java
// BAD — assumes result() is always populated
ToolExecutionResult result = mcpClient.executeTool(request);
Map<String, Object> data = (Map<String, Object>) result.result();  // NPE when content-only

// GOOD — check for null (content-only responses don't populate result())
ToolExecutionResult result = mcpClient.executeTool(request);
if (result.result() != null) {
    Map<String, Object> data = (Map<String, Object>) result.result();
    processStructured(data);
} else {
    processText(result.resultText());
}
```

---

## 4. McpToolProvider Configuration

### 4.1 Name Collision Prevention

```java
// BAD — two servers may have tools with the same name (e.g., "search")
McpToolProvider.builder()
    .mcpClients(weatherClient, productsClient)
    .build();

// GOOD — prefix tool names with client key
McpToolProvider.builder()
    .mcpClients(weatherClient, productsClient)
    .toolNameMapper((client, spec) -> client.key() + "_" + spec.name())
    .build();
// Tools: "weather-service_search", "products-service_search"
```

### 4.2 Mutually Exclusive Mappers

```java
// BAD — throws IllegalArgumentException at build time
McpToolProvider.builder()
    .mcpClients(mcpClient)
    .toolNameMapper((client, spec) -> "v2_" + spec.name())
    .toolSpecificationMapper((client, spec) ->
        spec.toBuilder().description("Updated: " + spec.description()).build())
    .build();

// GOOD — use toolSpecificationMapper when you need both name and description changes
McpToolProvider.builder()
    .mcpClients(mcpClient)
    .toolSpecificationMapper((client, spec) ->
        ToolSpecification.builder()
            .name("v2_" + spec.name())
            .description("Updated: " + spec.description())
            .parameters(spec.parameters())
            .metadata(spec.metadata())
            .build())
    .build();
```

### 4.3 Filter Before Mapping

```java
// Filter sees the ORIGINAL server tool name, not the mapped name
McpToolProvider.builder()
    .mcpClients(mcpClient)
    .filterToolNames("get_weather", "search_products")  // original names
    .toolNameMapper((client, spec) -> client.key() + "_" + spec.name())  // applied second
    .build();
// Result: tools named "weather_get_weather", "weather_search_products"
// McpToolExecutor sends original names ("get_weather", "search_products") to the server
```

### 4.4 Resilient Multi-Server Setup

```java
// BAD — one unreachable server fails the entire tool provision
McpToolProvider.builder()
    .mcpClients(weatherClient, productsClient, analyticsClient)
    .failIfOneServerFails(true)
    .build();

// GOOD — graceful degradation when non-critical servers are down
McpToolProvider.builder()
    .mcpClients(weatherClient, productsClient, analyticsClient)
    .failIfOneServerFails(false)  // default
    .toolNameMapper((client, spec) -> client.key() + "_" + spec.name())
    .build();
```

### 4.5 Tool Wrapper for Tracing

```java
// GOOD — add observability around every MCP tool execution
McpToolProvider.builder()
    .mcpClients(mcpClient)
    .toolWrapper(originalExecutor -> new ToolExecutor() {
        @Override
        public String execute(ToolExecutionRequest request, Object memoryId) {
            var span = tracer.spanBuilder("mcp.tool." + request.name()).startSpan();
            try (var scope = span.makeCurrent()) {
                String result = originalExecutor.execute(request, memoryId);
                span.setAttribute("mcp.result.length", result.length());
                return result;
            } catch (Exception e) {
                span.recordException(e);
                throw e;
            } finally {
                span.end();
            }
        }
    })
    .build();
```

### 4.6 Dynamic Client Management

```java
// GOOD — add/remove MCP clients at runtime (thread-safe via CopyOnWriteArrayList)
McpToolProvider provider = McpToolProvider.builder()
        .mcpClients(initialClient)
        .build();

// New server becomes available
provider.addMcpClient(newClient);

// Server decommissioned
provider.removeMcpClient(oldClient);

// Adjust filtering at runtime
provider.addFilter((client, tool) -> !tool.name().startsWith("admin_"));

// Reset all filters
provider.resetFilters();
```

### 4.7 Resources as Synthetic Tools

```java
// GOOD — let the LLM discover and read MCP resources autonomously
McpToolProvider.builder()
    .mcpClients(mcpClient)
    .resourcesAsToolsPresenter(DefaultMcpResourcesAsToolsPresenter.builder().build())
    .build();
// Adds two synthetic tools:
//   list_resources  — returns JSON array of all resources
//   get_resource    — reads a specific resource by URI and mcpServer (client key)
```

---

## 5. Resources & Prompts

### 5.1 Reading Resources

```java
// GOOD — handle both text and blob resource contents
McpReadResourceResult result = mcpClient.readResource("file:///project/src/main.rs");
for (McpResourceContents contents : result.contents()) {
    if (contents instanceof McpTextResourceContents text) {
        processText(text.text());
    } else if (contents instanceof McpBlobResourceContents blob) {
        byte[] data = Base64.getDecoder().decode(blob.blob());
        processBinary(data);
    }
}
```

### 5.2 Using Prompts

```java
// GOOD — render prompt and convert to ChatMessages
McpGetPromptResult result = mcpClient.getPrompt("code_review", Map.of("language", "kotlin"));

List<ChatMessage> chatMessages = new ArrayList<>();
for (McpPromptMessage msg : result.messages()) {
    chatMessages.add(msg.toChatMessage());
}

// BAD — assistant role with non-text content throws exception
// Ensure prompt messages with role "assistant" contain only text content
```

### 5.3 Resource Templates

```java
// GOOD — list and use resource templates for dynamic resources
List<McpResourceTemplate> templates = mcpClient.listResourceTemplates();
// templates contain URI templates like "file:///{path}" or "db://users/{userId}"

// Use the template by substituting variables in the URI
McpReadResourceResult result = mcpClient.readResource("db://users/12345");
```

---

## 6. Error Handling

### 6.1 Three-Layer Error Model

```java
// Layer 1: JSON-RPC protocol errors — thrown as exceptions
try {
    ToolExecutionResult result = mcpClient.executeTool(request);
} catch (ToolArgumentsException e) {
    // Error code -32602: invalid parameters
    log.warn("Invalid tool arguments: {} (code: {})", e.getMessage(), e.errorCode());
    return "Please check the tool arguments: " + e.getMessage();
} catch (ToolExecutionException e) {
    // All other JSON-RPC errors + isError:true tool results
    log.error("Tool execution failed: {} (code: {})", e.getMessage(), e.errorCode());
    return "Tool failed: " + e.getMessage();
}

// Layer 3: Transport failures
try {
    ToolExecutionResult result = mcpClient.executeTool(request);
} catch (ToolExecutionException e) {
    if (e.getCause() instanceof java.util.concurrent.ExecutionException) {
        log.error("Transport failure (network, connection drop): {}", e.getMessage());
    }
    // Timeout case: no exception thrown, result contains timeout message
}
```

### 6.2 Timeout Handling

```java
// Timeout returns a ToolExecutionResult (not an exception) with the configured message
McpClient mcpClient = DefaultMcpClient.builder()
        .transport(transport)
        .key("slow-service")
        .toolExecutionTimeout(Duration.ofSeconds(30))
        .toolExecutionTimeoutErrorMessage("The slow-service tool timed out after 30s. Try again later.")
        .build();

// When timeout occurs:
// 1. McpCancellationNotification is sent to the server
// 2. ToolExecutionResult is returned with:
//    - resultText() = "The slow-service tool timed out after 30s. Try again later."
//    - isError() = true
```

### 6.3 Error Propagation in toolWrapper

```java
// BAD — swallows errors in wrapper
McpToolProvider.builder()
    .mcpClients(mcpClient)
    .toolWrapper(executor -> (request, memoryId) -> {
        try {
            return executor.execute(request, memoryId);
        } catch (Exception e) {
            return "Something went wrong";  // loses error context
        }
    })
    .build();

// GOOD — propagate exceptions and preserve error signals
McpToolProvider.builder()
    .mcpClients(mcpClient)
    .toolWrapper(executor -> (request, memoryId) -> {
        try {
            return executor.execute(request, memoryId);
        } catch (ToolArgumentsException e) {
            log.warn("Invalid args for {}: {}", request.name(), e.getMessage());
            throw e;  // let the framework handle it
        } catch (ToolExecutionException e) {
            log.error("Tool {} failed: {}", request.name(), e.getMessage());
            throw e;
        }
    })
    .build();
```

---

## 7. Observability

### 7.1 McpClientListener for Metrics

```java
McpClient mcpClient = DefaultMcpClient.builder()
        .transport(transport)
        .key("weather-service")
        .listener(new McpClientListener() {
            @Override
            public void beforeExecuteTool(McpCallContext context) {
                metrics.startTimer("mcp.tool." + extractToolName(context));
            }

            @Override
            public void afterExecuteTool(McpCallContext ctx, ToolExecutionResult result,
                                          Map<String, Object> rawResult) {
                metrics.stopTimer("mcp.tool." + extractToolName(ctx));
                if (result.isError()) {
                    metrics.increment("mcp.tool.errors." + extractToolName(ctx));
                }
            }

            @Override
            public void onExecuteToolError(McpCallContext ctx, Throwable error) {
                metrics.increment("mcp.tool.failures." + extractToolName(ctx));
            }
        })
        .build();
```

### 7.2 Using rawResult for Custom structuredContent Inspection

```java
// The afterExecuteTool rawResult gives access to the full JSON-RPC response
new McpClientListener() {
    @Override
    public void afterExecuteTool(McpCallContext ctx, ToolExecutionResult result,
                                  Map<String, Object> rawResult) {
        // rawResult contains: {result: {content: [...], structuredContent: {...}, isError: false}}
        Map<String, Object> resultMap = (Map<String, Object>) rawResult.get("result");
        if (resultMap != null && resultMap.containsKey("structuredContent")) {
            // Process structuredContent separately from what the LLM sees
            Object structured = resultMap.get("structuredContent");
            auditLog.record(extractToolName(ctx), structured);
        }
    }
}
```

### 7.3 Correlating MCP Calls with AI Service Invocations

```java
new McpClientListener() {
    @Override
    public void beforeExecuteTool(McpCallContext context) {
        InvocationContext invCtx = context.invocationContext();
        if (invCtx != null) {
            Object chatMemoryId = invCtx.chatMemoryId();
            log.info("MCP tool call for session: {}", chatMemoryId);
        }
    }
}
```

`invocationContext()` is `null` when the MCP client is called outside of an AI Service invocation (e.g., direct `mcpClient.executeTool()` calls).

### 7.4 Server Log Message Handling

```java
// BAD — using default handler without alerting on errors
McpClient mcpClient = DefaultMcpClient.builder()
        .transport(transport)
        .build();
// DefaultMcpLogMessageHandler just forwards to SLF4J

// GOOD — custom handler with alerting for server errors
McpClient mcpClient = DefaultMcpClient.builder()
        .transport(transport)
        .key("critical-service")
        .logHandler(logMessage -> {
            switch (logMessage.level()) {
                case ERROR -> {
                    alerting.sendPagerDuty("MCP server error: " + logMessage.data());
                    log.error("[MCP:{}] {}", logMessage.logger(), logMessage.data());
                }
                case WARNING -> log.warn("[MCP:{}] {}", logMessage.logger(), logMessage.data());
                default -> log.debug("[MCP:{}] {}", logMessage.logger(), logMessage.data());
            }
        })
        .build();
```

---

## 8. Protocol Compliance

### 8.1 Protocol Version

```java
// Default: 2025-11-25 (latest MCP spec)
McpClient mcpClient = DefaultMcpClient.builder()
        .transport(transport)
        .key("my-service")
        .build();
// Sends: { "protocolVersion": "2025-11-25" } in initialize request

// Override for older servers (rarely needed)
McpClient mcpClient = DefaultMcpClient.builder()
        .transport(transport)
        .key("legacy-service")
        .protocolVersion("2024-11-05")
        .build();
```

### 8.2 Roots Configuration

```java
// GOOD — provide file system roots so the server knows its scope
McpClient mcpClient = DefaultMcpClient.builder()
        .transport(transport)
        .key("code-assistant")
        .roots(List.of(
            new McpRoot("file:///project/src", "Source code"),
            new McpRoot("file:///project/docs", "Documentation")
        ))
        .build();

// Update roots at runtime (sends notifications/roots/list_changed to server)
mcpClient.setRoots(List.of(
    new McpRoot("file:///project/src", "Source code"),
    new McpRoot("file:///project/tests", "Tests")
));
```

### 8.3 Capabilities Awareness

```java
// NOTE: Client advertises roots capability only
// { "capabilities": { "roots": { "listChanged": true } } }
// Sampling and elicitation are NOT supported in LangChain4j MCP client (as of 1.18.1-beta28)

// Server capabilities from initialize response are logged at DEBUG level
// but are NOT used for feature gating — the client will attempt operations
// regardless of whether the server declared support for them
```

### 8.4 MCP Registry Client

```java
// GOOD — discover MCP servers from a registry
McpRegistryClient registryClient = DefaultMcpRegistryClient.builder()
        .baseUrl("https://registry.modelcontextprotocol.io")
        .build();

McpServerListResult servers = registryClient.listServers(
        McpServerListRequest.builder()
                .query("weather")
                .build());

// WARNING — verify trust before running discovered servers
// Public registry servers may contain malicious tools
for (McpServerInfo server : servers.servers()) {
    log.info("Found: {} ({})", server.name(), server.description());
    // Manually verify and approve before connecting
}
```

### 8.5 Historical 1.15.0 MCP Updates

- Multiple `McpClientListener` instances can be registered, so metrics, audit, and cache listeners can stay separate.
- Additional listener event types are emitted; avoid assuming only tool execution callbacks exist.
- `StreamableHttpMcpTransport` exposes the negotiated MCP session ID for correlation. Treat it as sensitive metadata.
- Use the MCP tool result extractor hook when normalizing `structuredContent` / `content` before the LLM sees it.
- Resource-list cache behavior was fixed; dynamic resource servers should still emit list-changed notifications.
- MCP STDERR logs are labeled as STDERR, making stdio diagnostics less ambiguous.

---

## Anti-Patterns Reference Table

| Anti-Pattern | Problem | Recommendation |
|---|---|---|
| **Assuming `content[0].text` reaches the LLM** | When `structuredContent` is present, LangChain4j ignores `content` entirely. LLM receives `JSON.stringify(structuredContent)` | Don't return `structuredContent` from the server, or use `toolWrapper` to intercept |
| **Returning non-text content blocks** | `extractSuccessfulResult()` throws `RuntimeException` for `type: "image"`, `type: "audio"`, etc. | Ensure MCP tools return `type: "text"` content blocks when `structuredContent` is not used |
| **Not setting `key` on `McpClient`** | Defaults to random UUID. Makes filtering, logging, and `get_resource` difficult | Always set `key("descriptive-name")` |
| **Using `HttpMcpTransport`** | Deprecated since 1.4.0-beta10, will be removed | Migrate to `StreamableHttpMcpTransport` |
| **Setting `toolNameMapper` and `toolSpecificationMapper` together** | `IllegalArgumentException` at build time | Use one or the other, never both |
| **Ignoring `isError` in custom `toolWrapper`** | `ToolExecutionException` from `isError: true` responses carries the error message. Swallowing loses the error signal | Propagate `isError` and exceptions through custom wrappers |
| **Zero `toolExecutionTimeout`** | Disables timeout entirely. Hung server blocks the AI Service indefinitely | Always set a reasonable timeout (default 60s) |
| **Ignoring `cacheToolList` behavior** | With `cacheToolList(true)` (default), tools are fetched once. Without `notifications/tools/list_changed`, client uses stale data | Ensure server sends notifications, or set `cacheToolList(false)`, or call `evictToolListCache()` |
| **WebSocket transport with non-Quarkus servers** | Developed for Quarkus compatibility only; behavior with other servers is not guaranteed | Use `StreamableHttpMcpTransport` for non-Quarkus servers |
| **Not closing `McpClient`** | Leaks subprocesses (stdio), HTTP connections, or WebSocket connections | Close via try-with-resources or Spring `destroyMethod = "close"` |
| **Relying on `result()` from content-only responses** | `result()` is `null` when only `content` is present (no `structuredContent`) | Check for `null` before using `result()` |
| **Large `structuredContent` payloads** | Entire JSON stringified and sent as tool result text. Wastes tokens, may exceed context limits | Design concise schemas or intercept with `toolWrapper` to summarize |
| **Not handling `ToolArgumentsException`** | Error code `-32602` is distinct from `ToolExecutionException` | Catch separately for argument validation error handling |
| **Traffic logging in production** | Tool arguments may contain PII, secrets, or sensitive data | Disable `logRequests`/`logResponses` in production |
| **Static headers with rotating tokens** | `customHeaders(Map)` captures the token at build time. Expired tokens cause auth failures | Use `McpHeadersSupplier` for per-call dynamic header injection |
| **No TLS for remote production servers** | `http://` exposes tool arguments, results, and auth headers in plaintext | Always use `https://` with `sslContext(...)` in production |
| **Multiple servers without `toolNameMapper`** | Tools with the same name from different servers collide | Use `toolNameMapper((client, spec) -> client.key() + "_" + spec.name())` |

---

*Source: [langchain4j/langchain4j](https://github.com/langchain4j/langchain4j) release `1.18.1` / `1.18.1-beta28`. All code patterns are based on merged source and official release notes. Last verified: August 2026.*
