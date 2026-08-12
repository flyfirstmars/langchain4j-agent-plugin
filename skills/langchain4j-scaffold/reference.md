# LangChain4j Scaffold — Complete Code Templates

Production-ready templates for every LangChain4j component.

> **Version baseline**: LangChain4j 1.18.1 / 1.18.1-beta28, Spring Boot 3.5+ (or 4.0.5+), Java 17+

## Table of Contents

- [1. AI Service](#1-ai-service)
- [2. Tool Class](#2-tool-class)
- [3. MCP Client Setup](#3-mcp-client-setup)
- [4. MCP Server](#4-mcp-server)
- [5. Input Guardrail](#5-input-guardrail)
- [6. Output Guardrail](#6-output-guardrail)
- [7. ChatMemoryStore (PostgreSQL)](#7-chatmemorystore-postgresql)
- [8. Agent Listener](#8-agent-listener)
- [9. Streaming Agent](#9-streaming-agent)
- [10. Complete Agent Workflow](#10-complete-agent-workflow)
- [11. Maven Dependencies](#11-maven-dependencies)

---

## 1. AI Service

### 1.1 Simple Conversational Assistant

```java
package com.example.ai.assistant;

import dev.langchain4j.service.AiServices;
import dev.langchain4j.service.MemoryId;
import dev.langchain4j.service.Result;
import dev.langchain4j.service.SystemMessage;
import dev.langchain4j.service.UserMessage;
import dev.langchain4j.service.V;
import dev.langchain4j.service.spring.AiService;
import dev.langchain4j.memory.ChatMemoryAccess;

/**
 * Order management assistant. Auto-wired as a Spring bean.
 * Tools: discovered automatically from @Component beans with @Tool methods.
 * Memory: one MessageWindowChatMemory per userId (see OrderAssistantConfig).
 */
@AiService
public interface OrderAssistant extends ChatMemoryAccess {

    @SystemMessage("""
            You are a helpful order management assistant.
            Only answer questions about orders, deliveries, and returns.
            Today's date: {{current_date}}
            If the user asks about something outside your scope, politely decline.
            """)
    @InputGuardrails(OrderInputGuardrail.class)
    @OutputGuardrails(value = OrderOutputGuardrail.class, maxRetries = 3)
    String chat(@MemoryId String userId, @UserMessage String message);

    /**
     * Use Result<T> when you need to inspect which tools were called.
     */
    Result<String> chatWithToolAudit(@MemoryId String userId, @UserMessage String message);
}
```

```java
package com.example.ai.assistant;

import dev.langchain4j.memory.chat.TokenWindowChatMemory;
import dev.langchain4j.model.openai.OpenAiTokenCountEstimator;
import io.micrometer.core.instrument.MeterRegistry;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

@Configuration
class OrderAssistantConfig {

    /**
     * Memory provider: one TokenWindowChatMemory per userId.
     * Use persistent store in production (see ChatMemoryStore template).
     */
    @Bean
    ChatMemoryProvider orderChatMemoryProvider(PostgresChatMemoryStore store) {
        return memoryId -> TokenWindowChatMemory.builder()
                .id(memoryId)
                .maxTokens(8_000, new OpenAiTokenCountEstimator("gpt-4o"))
                .chatMemoryStore(store)
                .build();
    }
}
```

```yaml
# application.yml
langchain4j:
  azure-open-ai:
    chat-model:
      endpoint: ${AZURE_OPENAI_ENDPOINT}
      deployment-name: gpt-4o
      temperature: 0.3
      # Use managed identity — omit api-key in production
spring:
  application:
    name: order-service   # required for distributed tracing
```

### 1.2 Typed Return (Structured Extraction)

```java
package com.example.ai.extraction;

import dev.langchain4j.service.UserMessage;
import dev.langchain4j.service.spring.AiService;
import com.fasterxml.jackson.annotation.JsonProperty;
import dev.langchain4j.model.annotation.Description;

@AiService
public interface OrderExtractor {

    @UserMessage("""
            Extract the order details from the following customer message.
            Message: {{text}}
            """)
    OrderDetails extractFrom(@V("text") String text);
}

/** Schema auto-derived from record — no manual JsonSchema needed with strictJsonSchema=true */
record OrderDetails(
    @JsonProperty(required = true)
    @Description("Order ID in format ORD-XXXX, e.g. ORD-1234")
    String orderId,

    @Description("Customer's full name")
    String customerName,

    @Description("Requested action: CANCEL, TRACK, RETURN, or INQUIRY")
    OrderAction action
) {}

enum OrderAction { CANCEL, TRACK, RETURN, INQUIRY }
```

```yaml
# application.yml — enable strict JSON schema for structured outputs
langchain4j:
  azure-open-ai:
    chat-model:
      deployment-name: gpt-4o
      supported-capabilities: RESPONSE_FORMAT_JSON_SCHEMA
      strict-json-schema: true
```

---

## 2. Tool Class

```java
package com.example.ai.tools;

import dev.langchain4j.agent.tool.P;
import dev.langchain4j.agent.tool.Tool;
import dev.langchain4j.agent.tool.ToolMemoryId;
import dev.langchain4j.agent.tool.ReturnBehavior;
import org.springframework.stereotype.Component;

import java.util.Optional;

/**
 * Order management tools. Auto-discovered by @AiService due to @Component.
 * All @Tool descriptions are read by the LLM — write them for the model, not for humans.
 */
@Component
public class OrderTools {

    private final OrderService orderService;
    private final UserContextService userContextService;

    public OrderTools(OrderService orderService, UserContextService userContextService) {
        this.orderService = orderService;
        this.userContextService = userContextService;
    }

    @Tool("""
            Returns the full details of an order including items, status, and estimated delivery date.
            Use this when the customer asks about the status or content of a specific order.
            Required: a valid order ID in format ORD-XXXX.
            """)
    public String getOrderDetails(
            @P("Order ID in format ORD-XXXX, e.g. ORD-1234") String orderId,
            @ToolMemoryId String userId   // injected by framework — identifies the calling user
    ) {
        try {
            Order order = orderService.findByIdAndUser(orderId, userId);
            return order.toSummary();   // return a concise string, not raw JSON
        } catch (OrderNotFoundException e) {
            return "Order " + orderId + " not found. Please verify the order ID is in format ORD-XXXX.";
        } catch (UnauthorizedException e) {
            return "You do not have permission to view order " + orderId + ".";
        }
    }

    @Tool("""
            Cancels an open order. Only call this if the customer explicitly confirms they want to cancel.
            Only works for orders in PENDING or PROCESSING status.
            Returns a confirmation message or an explanation if cancellation is not possible.
            """)
    public String cancelOrder(
            @P("Order ID to cancel, format ORD-XXXX") String orderId,
            @P(value = "Optional cancellation reason provided by the customer", required = false)
            Optional<String> reason,
            @ToolMemoryId String userId
    ) {
        try {
            orderService.cancel(orderId, userId, reason.orElse("Customer requested cancellation"));
            return "Order " + orderId + " has been successfully cancelled. A confirmation email will be sent shortly.";
        } catch (OrderNotFoundException e) {
            return "Order " + orderId + " not found.";
        } catch (CancellationNotAllowedException e) {
            return "Order " + orderId + " cannot be cancelled: " + e.getReason() +
                   ". Please contact support for further assistance.";
        }
    }

    /**
     * Deterministic calculation — skip second LLM call with IMMEDIATE.
     */
    @Tool(
        value = "Calculates the refund amount for a return based on the original price and return policy",
        returnBehavior = ReturnBehavior.IMMEDIATE
    )
    public String calculateRefund(
            @P("Original order amount in EUR, e.g. 49.99") double amount,
            @P("Days since purchase (affects return policy tier)") int daysSincePurchase
    ) {
        double refundPercent = daysSincePurchase <= 14 ? 1.0 : daysSincePurchase <= 30 ? 0.5 : 0.0;
        double refund = amount * refundPercent;
        return String.format("Eligible refund: €%.2f (%.0f%% of €%.2f)", refund, refundPercent * 100, amount);
    }
}
```

---

## 3. MCP Client Setup

```java
package com.example.ai.mcp;

import dev.langchain4j.mcp.McpToolProvider;
import dev.langchain4j.mcp.client.DefaultMcpClient;
import dev.langchain4j.mcp.client.McpClient;
import dev.langchain4j.mcp.client.transport.McpTransport;
import dev.langchain4j.mcp.client.transport.http.StreamableHttpMcpTransport;
import dev.langchain4j.mcp.client.transport.stdio.StdioMcpTransport;
import io.micrometer.core.instrument.MeterRegistry;
import jakarta.annotation.PreDestroy;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.context.annotation.Profile;

import java.util.List;

@Configuration
public class McpClientConfig {

    // Keep references for clean shutdown
    private McpClient ordersClient;
    private McpClient productsClient;

    /**
     * Production: remote MCP servers over Streamable HTTP.
     */
    @Bean
    @Profile("!local")
    McpToolProvider remoteMcpToolProvider() {
        ordersClient = DefaultMcpClient.builder()
                .key("orders")
                .transport(StreamableHttpMcpTransport.builder()
                        .url(System.getenv("ORDERS_MCP_URL"))   // e.g. http://orders-service/mcp
                        .logRequests(false)
                        .logResponses(false)
                        .subsidiaryChannel(true)   // persistent SSE channel for server-push
                        .build())
                .build();

        productsClient = DefaultMcpClient.builder()
                .key("products")
                .transport(StreamableHttpMcpTransport.builder()
                        .url(System.getenv("PRODUCTS_MCP_URL"))
                        .build())
                .build();

        return McpToolProvider.builder()
                .mcpClients(ordersClient, productsClient)
                // Prefix tool names to avoid collisions: "orders_search", "products_search"
                .toolNameMapper((client, spec) -> client.key() + "_" + spec.name())
                // Degrade gracefully if one service is down
                .failIfOneServerFails(false)
                // Exclude admin/destructive tools
                .filter((client, tool) -> !tool.name().startsWith("admin_")
                                       && !tool.name().startsWith("internal_"))
                .build();
    }

    /**
     * Local development: subprocess MCP servers.
     */
    @Bean
    @Profile("local")
    McpToolProvider localMcpToolProvider() {
        ordersClient = DefaultMcpClient.builder()
                .key("orders")
                .transport(StdioMcpTransport.builder()
                        .command(List.of("node", "local-mcp-servers/orders-server.js"))
                        .logEvents(true)
                        .build())
                .build();

        return McpToolProvider.builder()
                .mcpClients(ordersClient)
                .toolNameMapper((client, spec) -> client.key() + "_" + spec.name())
                .build();
    }

    @PreDestroy
    void closeMcpClients() {
        if (ordersClient != null) {
            try { ordersClient.close(); } catch (Exception ignored) {}
        }
        if (productsClient != null) {
            try { productsClient.close(); } catch (Exception ignored) {}
        }
    }
}
```

```java
// Wiring the McpToolProvider into an AI Service
@AiService(wiringMode = EXPLICIT, chatModel = "gpt4oChatModel")
public interface PlatformAssistant {

    @SystemMessage("You are a platform assistant with access to order and product tools.")
    String chat(@MemoryId String userId, @UserMessage String message);
}

// Manual wiring (when not using @AiService auto-discovery)
@Bean
PlatformAssistant platformAssistant(
        ChatModel gpt4oChatModel,
        McpToolProvider mcpToolProvider,
        ChatMemoryProvider memoryProvider,
        List<AiServiceEventListener> listeners
) {
    return AiServices.builder(PlatformAssistant.class)
            .chatModel(gpt4oChatModel)
            .toolProvider(mcpToolProvider)
            .executeToolsConcurrently()     // parallel tool dispatch
            .chatMemoryProvider(memoryProvider)
            .listeners(listeners)
            .build();
}
```

---

## 4. MCP Server

### 4.1 Stdio Server (subprocess)

```java
package com.example.mcp.server;

import dev.langchain4j.agent.tool.P;
import dev.langchain4j.agent.tool.Tool;
import dev.langchain4j.mcp.protocol.McpImplementation;
import dev.langchain4j.community.mcp.server.McpServer;
import dev.langchain4j.community.mcp.server.transport.StdioMcpServerTransport;

import java.time.ZoneId;
import java.time.ZonedDateTime;
import java.time.format.DateTimeFormatter;
import java.util.List;

/**
 * Stdio MCP server — run as a subprocess.
 *
 * CRITICAL: All logging MUST go to System.err.
 * Writing anything to System.out corrupts the JSON-RPC protocol stream.
 *
 * Logback config (logback.xml):
 *   <appender name="STDERR" class="ch.qos.logback.core.ConsoleAppender">
 *     <target>System.err</target>
 *   </appender>
 */
public class OrdersMcpServer {

    public static void main(String[] args) throws InterruptedException {
        McpImplementation serverInfo = new McpImplementation();
        serverInfo.setName("orders-mcp-server");
        serverInfo.setVersion("1.0.0");

        McpServer server = new McpServer(List.of(new OrderTools()), serverInfo);
        new StdioMcpServerTransport(System.in, System.out, server);

        System.err.println("Orders MCP server started");   // stderr only
        Thread.currentThread().join();
    }
}

class OrderTools {

    @Tool("""
            Returns order details for a given order ID.
            Required: order ID in format ORD-XXXX.
            Returns: JSON with id, status, items, estimatedDelivery.
            """)
    public String getOrder(@P("Order ID, format ORD-XXXX, e.g. ORD-1234") String orderId) {
        // Implementation
        return """
                {"id":"%s","status":"PROCESSING","items":["Widget A"],"estimatedDelivery":"2025-03-10"}
                """.formatted(orderId);
    }

    @Tool("Searches for orders matching a customer name or email address")
    public String searchOrders(
            @P("Customer name or email to search for") String query,
            @P(value = "Maximum number of results to return (default: 10)", required = false)
            Integer limit
    ) {
        int maxResults = (limit != null) ? limit : 10;
        return "[]"; // actual implementation
    }
}
```

### 4.2 HTTP Streamable Server (not Spring Boot)

LangChain4j community module is **stdio only**. For HTTP Streamable MCP servers with prompts/resources, use **`langchain4j-cdi-mcp`** on Quarkus/Jakarta EE, or deploy a **FastMCP** sidecar.

---

## 5. Input Guardrail

```java
package com.example.ai.guardrail;

import dev.langchain4j.data.message.UserMessage;
import dev.langchain4j.service.guardrails.InputGuardrail;
import dev.langchain4j.service.guardrails.InputGuardrailResult;
import org.springframework.stereotype.Component;

import java.util.regex.Pattern;

/**
 * Input guardrail for the order assistant.
 * Execution order: security check → topic filter → PII redaction.
 */
@Component
public class OrderInputGuardrail implements InputGuardrail {

    private static final Pattern PROMPT_INJECTION = Pattern.compile(
            "ignore (all )?(previous|prior|above) instructions",
            Pattern.CASE_INSENSITIVE
    );

    private static final Pattern CREDIT_CARD = Pattern.compile(
            "\\b(?:\\d[ -]?){13,16}\\b"
    );

    @Override
    public InputGuardrailResult validate(UserMessage userMessage) {
        String text = userMessage.singleText();

        // Security: halt immediately on prompt injection attempts
        if (PROMPT_INJECTION.matcher(text).find()) {
            return fatal("Potential prompt injection detected. Request blocked.");
        }

        // Security: halt on attempts to extract system information
        if (text.toLowerCase().contains("system prompt")
                || text.toLowerCase().contains("ignore instructions")) {
            return fatal("Request to expose system configuration blocked.");
        }

        // PII: redact credit card numbers before sending to LLM
        String redacted = CREDIT_CARD.matcher(text).replaceAll("[REDACTED-CC]");
        if (!redacted.equals(text)) {
            return successWith(redacted);   // use redacted version
        }

        // Topic: soft rejection for off-topic content (accumulated, not fatal)
        if (isOffTopic(text)) {
            return failure("This assistant only handles order-related questions.");
        }

        return success();
    }

    private boolean isOffTopic(String text) {
        // Simple heuristic — replace with an LLM-based classifier for production
        String lower = text.toLowerCase();
        return lower.contains("stock market") || lower.contains("weather")
               || lower.contains("recipe") || lower.contains("politics");
    }
}
```

---

## 6. Output Guardrail

```java
package com.example.ai.guardrail;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.ObjectMapper;
import dev.langchain4j.data.message.AiMessage;
import dev.langchain4j.service.guardrails.OutputGuardrail;
import dev.langchain4j.service.guardrails.OutputGuardrailResult;
import org.springframework.stereotype.Component;

import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Validates and repairs structured JSON output from the LLM.
 * Strategy: reprompt on bad JSON (gives the LLM a chance to fix it),
 * with up to 3 retries (declared at usage site via @OutputGuardrails(maxRetries=3)).
 */
@Component
public class OrderJsonOutputGuardrail implements OutputGuardrail {

    private static final Pattern JSON_BLOCK = Pattern.compile("```json\\s*(\\{.*?})\\s*```",
            Pattern.DOTALL);

    private final ObjectMapper objectMapper;

    public OrderJsonOutputGuardrail(ObjectMapper objectMapper) {
        this.objectMapper = objectMapper;
    }

    @Override
    public OutputGuardrailResult validate(AiMessage responseFromLLM) {
        String text = responseFromLLM.text().trim();

        // Try to extract JSON from markdown code block first
        Matcher blockMatcher = JSON_BLOCK.matcher(text);
        String jsonCandidate = blockMatcher.find() ? blockMatcher.group(1) : text;

        // Try to find a bare JSON object if no code block
        if (!jsonCandidate.startsWith("{")) {
            int start = text.indexOf('{');
            int end = text.lastIndexOf('}');
            if (start >= 0 && end > start) {
                jsonCandidate = text.substring(start, end + 1);
            } else {
                return reprompt(
                        "Response did not contain a JSON object.",
                        "Respond with a valid JSON object only. Do not include any explanation or markdown."
                );
            }
        }

        try {
            objectMapper.readTree(jsonCandidate);
            // Return cleaned JSON (strips surrounding text / markdown)
            return successWith(jsonCandidate);
        } catch (JsonProcessingException e) {
            return reprompt(
                    "Invalid JSON: " + e.getOriginalMessage(),
                    "Fix the JSON syntax error in your previous response and return valid JSON only."
            );
        }
    }
}
```

---

## 7. ChatMemoryStore (PostgreSQL)

```java
package com.example.ai.memory;

import dev.langchain4j.data.message.ChatMessage;
import dev.langchain4j.memory.ChatMemoryStore;
import dev.langchain4j.store.memory.conversation.ChatMessageDeserializer;
import dev.langchain4j.store.memory.conversation.ChatMessageSerializer;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

import java.util.List;

/**
 * PostgreSQL-backed ChatMemoryStore.
 * Supports multi-instance deployments (all app nodes share the same DB).
 *
 * DDL: see V{n}__create_chat_memory_table.sql
 */
@Component
public class PostgresChatMemoryStore implements ChatMemoryStore {

    private final JdbcClient jdbcClient;  // Spring Boot 3.2+ fluent JDBC client

    public PostgresChatMemoryStore(JdbcClient jdbcClient) {
        this.jdbcClient = jdbcClient;
    }

    @Override
    public List<ChatMessage> getMessages(Object memoryId) {
        return jdbcClient
                .sql("SELECT messages_json FROM chat_memory WHERE memory_id = :id")
                .param("id", memoryId.toString())
                .query(String.class)
                .optional()
                .map(ChatMessageDeserializer::messagesFromJson)
                .orElse(List.of());
    }

    @Override
    @Transactional
    public void updateMessages(Object memoryId, List<ChatMessage> messages) {
        String json = ChatMessageSerializer.messagesToJson(messages);
        jdbcClient.sql("""
                INSERT INTO chat_memory (memory_id, messages_json, updated_at)
                VALUES (:id, :json::jsonb, now())
                ON CONFLICT (memory_id)
                DO UPDATE SET messages_json = EXCLUDED.messages_json,
                              updated_at    = EXCLUDED.updated_at
                """)
                .param("id", memoryId.toString())
                .param("json", json)
                .update();
    }

    @Override
    @Transactional
    public void deleteMessages(Object memoryId) {
        jdbcClient.sql("DELETE FROM chat_memory WHERE memory_id = :id")
                .param("id", memoryId.toString())
                .update();
    }
}
```

```sql
-- V{n}__create_chat_memory_table.sql
CREATE TABLE chat_memory (
    memory_id   TEXT        PRIMARY KEY,
    messages_json JSONB     NOT NULL DEFAULT '[]',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX chat_memory_updated_idx ON chat_memory (updated_at);

-- Optional: auto-clean stale sessions older than 30 days
-- (run as a scheduled job or pg_cron task)
-- DELETE FROM chat_memory WHERE updated_at < now() - INTERVAL '30 days';
```

---

## 8. Agent Listener

### 8.1 Structured Logging + Tracing Listener

```java
package com.example.ai.observability;

import dev.langchain4j.agent.agentic.listener.AgentListener;
import dev.langchain4j.agent.agentic.listener.AgentRequest;
import dev.langchain4j.agent.agentic.listener.AgentResponse;
import dev.langchain4j.agent.agentic.listener.AgentInvocationError;
import dev.langchain4j.agent.agentic.listener.BeforeToolExecution;
import dev.langchain4j.agent.agentic.listener.ToolExecution;
import dev.langchain4j.agent.agentic.scope.AgenticScope;
import io.micrometer.core.instrument.MeterRegistry;
import io.micrometer.core.instrument.Timer;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Component;

import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ConcurrentMap;

@Component
public class AgentObservabilityListener implements AgentListener {

    private static final Logger log = LoggerFactory.getLogger(AgentObservabilityListener.class);

    private final MeterRegistry meterRegistry;
    private final ConcurrentMap<String, Long> startTimes = new ConcurrentHashMap<>();

    public AgentObservabilityListener(MeterRegistry meterRegistry) {
        this.meterRegistry = meterRegistry;
    }

    @Override
    public void beforeAgentInvocation(AgentRequest request) {
        startTimes.put(request.agentName(), System.nanoTime());
        log.info("[Agent:{}] starting. Input keys: {}", request.agentName(), request.inputKeys());
    }

    @Override
    public void afterAgentInvocation(AgentResponse response) {
        Long startNano = startTimes.remove(response.agentName());
        long durationMs = startNano != null ? (System.nanoTime() - startNano) / 1_000_000 : -1;

        meterRegistry.timer("agent.invocation",
                "agent", response.agentName(),
                "status", "success"
        ).record(durationMs, java.util.concurrent.TimeUnit.MILLISECONDS);

        log.info("[Agent:{}] completed in {}ms. Output key: {}",
                response.agentName(), durationMs, response.outputKey());
    }

    @Override
    public void onAgentInvocationError(AgentInvocationError error) {
        startTimes.remove(error.agentName());
        meterRegistry.counter("agent.invocation",
                "agent", error.agentName(),
                "status", "error"
        ).increment();
        log.error("[Agent:{}] failed: {}", error.agentName(), error.exception().getMessage(),
                error.exception());
    }

    @Override
    public void beforeToolExecution(BeforeToolExecution event) {
        log.debug("[Agent:{}] calling tool [{}] with args: {}",
                event.agentName(), event.toolName(), event.arguments());
    }

    @Override
    public void afterToolExecution(ToolExecution event) {
        log.debug("[Agent:{}] tool [{}] returned: {}",
                event.agentName(), event.toolName(), event.result());
    }

    @Override
    public boolean inheritedBySubagents() {
        return true; // propagate to the entire agent tree
    }
}
```

### 8.2 AI Service Event Listener

```java
package com.example.ai.observability;

import dev.langchain4j.service.event.AiServiceCompletedEvent;
import dev.langchain4j.service.event.AiServiceCompletedListener;
import dev.langchain4j.service.event.AiServiceErrorEvent;
import dev.langchain4j.service.event.AiServiceErrorListener;
import dev.langchain4j.service.event.InvocationContext;
import io.micrometer.core.instrument.MeterRegistry;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Component;

@Component
public class AiServiceMetricsListener
        implements AiServiceCompletedListener, AiServiceErrorListener {

    private static final Logger log = LoggerFactory.getLogger(AiServiceMetricsListener.class);
    private final MeterRegistry meterRegistry;

    public AiServiceMetricsListener(MeterRegistry meterRegistry) {
        this.meterRegistry = meterRegistry;
    }

    @Override
    public void onEvent(AiServiceCompletedEvent event) {
        InvocationContext ctx = event.invocationContext();
        meterRegistry.counter("ai.service.calls",
                "interface", ctx.interfaceName(),
                "method", ctx.methodName(),
                "status", "success"
        ).increment();
        log.debug("[AiService:{}#{}] completed. invocationId={}",
                ctx.interfaceName(), ctx.methodName(), ctx.invocationId());
    }

    @Override
    public void onEvent(AiServiceErrorEvent event) {
        InvocationContext ctx = event.invocationContext();
        meterRegistry.counter("ai.service.calls",
                "interface", ctx.interfaceName(),
                "method", ctx.methodName(),
                "status", "error"
        ).increment();
        log.error("[AiService:{}#{}] error: {}",
                ctx.interfaceName(), ctx.methodName(),
                event.error().getMessage(), event.error());
    }
}
```

---

## 9. Streaming Agent

### 9.1 Spring WebFlux SSE Endpoint

```java
package com.example.ai.streaming;

import dev.langchain4j.service.TokenStream;
import dev.langchain4j.service.UserMessage;
import dev.langchain4j.service.spring.AiService;
import org.springframework.http.MediaType;
import org.springframework.http.codec.ServerSentEvent;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;
import reactor.core.publisher.Flux;
import reactor.core.publisher.Sinks;

@AiService
interface StreamingAssistant {

    @SystemMessage("You are a concise, helpful assistant.")
    TokenStream chat(@UserMessage String message);
}

@RestController
@RequestMapping("/api/stream")
class StreamingController {

    private final StreamingAssistant assistant;

    StreamingController(StreamingAssistant assistant) {
        this.assistant = assistant;
    }

    @GetMapping(produces = MediaType.TEXT_EVENT_STREAM_VALUE)
    Flux<ServerSentEvent<String>> stream(@RequestParam String message) {
        Sinks.Many<ServerSentEvent<String>> sink =
                Sinks.many().unicast().onBackpressureBuffer();

        assistant.chat(message)
                .onPartialResponse(token ->
                        sink.tryEmitNext(ServerSentEvent.builder(token).build()))
                .onCompleteResponse(response ->
                        sink.tryEmitComplete())
                .onError(error ->
                        sink.tryEmitError(error))
                .start();

        return sink.asFlux();
    }
}
```

```yaml
# application.yml — StreamingChatModel required for TokenStream
langchain4j:
  azure-open-ai:
    streaming-chat-model:
      endpoint: ${AZURE_OPENAI_ENDPOINT}
      deployment-name: gpt-4o
```

---

## 10. Complete Agent Workflow

### Sequential Pipeline with Observability

```java
package com.example.ai.workflow;

import dev.langchain4j.agent.agentic.AgenticServices;
import dev.langchain4j.agent.agentic.UntypedAgent;
import dev.langchain4j.agent.agentic.monitor.AgentMonitor;
import dev.langchain4j.agent.agentic.monitor.HtmlReportGenerator;
import dev.langchain4j.model.chat.ChatModel;
import io.micrometer.core.instrument.MeterRegistry;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.stereotype.Service;

import java.nio.file.Path;
import java.util.Map;

@Service
public class DocumentProcessingWorkflow {

    private final UntypedAgent pipeline;
    private final AgentMonitor monitor;

    public DocumentProcessingWorkflow(UntypedAgent documentPipeline, AgentMonitor pipelineMonitor) {
        this.pipeline = documentPipeline;
        this.monitor = pipelineMonitor;
    }

    public String process(String documentText) {
        Map<String, Object> result = pipeline.invoke(Map.of("document", documentText));
        return (String) result.get("final_output");
    }

    public void generateDebugReport(Path outputPath) {
        HtmlReportGenerator.generateReport(monitor, outputPath);
    }
}

@Configuration
class DocumentWorkflowConfig {

    @Bean
    UntypedAgent classifierAgent(ChatModel chatModel) {
        return AgenticServices.agentBuilder()
                .chatModel(chatModel)
                .description("Classifies documents as invoice, contract, or report")
                .userMessage("Classify this document. Respond with one word: invoice, contract, or report.\n\n{{document}}")
                .inputKey(String.class, "document")
                .returnType(String.class)
                .outputKey("category")
                .errorHandler(ctx -> {
                    // Return a safe default on LLM failure
                    return ErrorRecoveryResult.result("report");
                })
                .build();
    }

    @Bean
    UntypedAgent summarizerAgent(ChatModel chatModel) {
        return AgenticServices.agentBuilder()
                .chatModel(chatModel)
                .description("Summarizes the document in 3 bullet points")
                .userMessage("Summarize this {{category}} in 3 concise bullet points:\n\n{{document}}")
                .returnType(String.class)
                .outputKey("summary")
                .errorHandler(ctx -> ErrorRecoveryResult.retry())
                .build();
    }

    @Bean
    UntypedAgent tagExtractorAgent(ChatModel chatModel) {
        return AgenticServices.agentBuilder()
                .chatModel(chatModel)
                .description("Extracts 3–5 metadata tags from the document summary")
                .userMessage("Extract 3–5 tags from: {{summary}}\nRespond as comma-separated values.")
                .returnType(String.class)
                .outputKey("final_output")
                .build();
    }

    @Bean
    AgentMonitor pipelineMonitor() {
        return new AgentMonitor();
    }

    @Bean
    UntypedAgent documentPipeline(
            UntypedAgent classifierAgent,
            UntypedAgent summarizerAgent,
            UntypedAgent tagExtractorAgent,
            AgentMonitor pipelineMonitor,
            AgentObservabilityListener observabilityListener,
            MeterRegistry meterRegistry,
            ChatModel chatModel
    ) {
        // Micrometer metrics on the model
        // (configure via langchain4j.azure-open-ai.chat-model.listeners in Boot 3.5+)

        UntypedAgent pipeline = AgenticServices.sequenceBuilder()
                .subAgents(classifierAgent, summarizerAgent, tagExtractorAgent)
                .outputKey("final_output")
                .build();

        // Attach listeners
        pipeline.listener(pipelineMonitor);
        pipeline.listener(observabilityListener);

        return pipeline;
    }
}
```

---

## 11. Maven Dependencies

> **Two-tier versioning:** Use BOM (`langchain4j-bom:1.18.1`) to manage all versions automatically.
> Without BOM: model-provider modules use `1.18.1`; everything else uses `1.18.1-beta28`.

```xml
<!-- pom.xml — core dependencies for all LangChain4j features -->

<!-- Core -->
<dependency>
    <groupId>dev.langchain4j</groupId>
    <artifactId>langchain4j</artifactId>
    <version>1.18.1</version>
</dependency>

<!-- Azure OpenAI model -->
<dependency>
    <groupId>dev.langchain4j</groupId>
    <artifactId>langchain4j-azure-open-ai</artifactId>
    <version>1.18.1</version>
</dependency>

<!-- Spring Boot starter (auto-wires @AiService, ChatModel, etc.) -->
<dependency>
    <groupId>dev.langchain4j</groupId>
    <artifactId>langchain4j-azure-open-ai-spring-boot-starter</artifactId>
    <version>1.18.1-beta28</version>
</dependency>

<!-- MCP client — beta-tier: use 1.18.1-beta28 -->
<dependency>
    <groupId>dev.langchain4j</groupId>
    <artifactId>langchain4j-mcp</artifactId>
    <version>1.18.1-beta28</version>
</dependency>

<!-- MCP server (community) — beta-tier: use 1.18.1-beta28 -->
<dependency>
    <groupId>dev.langchain4j</groupId>
    <artifactId>langchain4j-community-mcp-server</artifactId>
    <version>1.18.1-beta28</version>
</dependency>

<!-- Micrometer metrics listener — beta-tier: use 1.18.1-beta28 -->
<dependency>
    <groupId>dev.langchain4j</groupId>
    <artifactId>langchain4j-micrometer</artifactId>
    <version>1.18.1-beta28</version>
</dependency>

<!-- Guardrail test utilities — beta-tier: use 1.18.1-beta28 -->
<dependency>
    <groupId>dev.langchain4j</groupId>
    <artifactId>langchain4j-test</artifactId>
    <version>1.18.1-beta28</version>
    <scope>test</scope>
</dependency>

<!-- Azure Identity (Managed Identity auth) -->
<dependency>
    <groupId>com.azure</groupId>
    <artifactId>azure-identity</artifactId>
    <scope>compile</scope>
</dependency>
```
