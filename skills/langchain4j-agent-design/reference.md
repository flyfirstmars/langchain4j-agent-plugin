# LangChain4j Agent Design — Patterns & Examples

Complete code reference for all orchestration patterns.

> **Version baseline**: LangChain4j 1.18.1 / 1.18.1-beta28, Spring Boot 3.5+ (or 4.0.5+), Java 17+

> **1.14.0 notes:** account for `AgenticScope.executionContext`, `Collection`-based subagents, isolated invocation listener events, independently generated topology/execution reports, and improved typed A2A argument handling.

## Table of Contents

- [1. Sequential Pipeline](#1-sequential-pipeline)
- [2. Parallel Fan-Out / Fan-In](#2-parallel-fan-out--fan-in)
- [3. Loop / Iterative Refinement](#3-loop--iterative-refinement)
- [4. Conditional / Hub-and-Spoke](#4-conditional--hub-and-spoke)
- [5. Supervisor (LLM-Driven Planning)](#5-supervisor-llm-driven-planning)
- [6. Custom Planner](#6-custom-planner)
- [7. MCP Gateway Pattern](#7-mcp-gateway-pattern)
- [8. AgenticScope and TypedKeys](#8-agenticscope-and-typedkeys)
- [9. Memory in Agentic Workflows](#9-memory-in-agentic-workflows)
- [10. Declarative API](#10-declarative-api)
- [11. Streaming in Agents](#11-streaming-in-agents)
- [12. Error Recovery](#12-error-recovery)

---

## 1. Sequential Pipeline

Each agent's output becomes the next agent's input via `AgenticScope`.

```java
// 3-stage document processing pipeline
UntypedAgent classifierAgent = AgenticServices.agentBuilder()
    .chatModel(model)
    .description("Classifies the document type (invoice, contract, report)")
    .userMessage("Classify this document and set the category: {{document}}")
    .inputKey(String.class, "document")
    .returnType(String.class)
    .outputKey("category")
    .build();

UntypedAgent summarizerAgent = AgenticServices.agentBuilder()
    .chatModel(model)
    .description("Summarizes the document based on its category")
    .userMessage("Summarize this {{category}} document: {{document}}")
    .inputKey(String.class, "document")
    .returnType(String.class)
    .outputKey("summary")
    .build();

UntypedAgent tagExtractorAgent = AgenticServices.agentBuilder()
    .chatModel(model)
    .description("Extracts metadata tags from the document and summary")
    .userMessage("Extract tags from this {{category}} document summary: {{summary}}")
    .returnType(String.class)
    .outputKey("tags")
    .build();

// Wire the pipeline
UntypedAgent pipeline = AgenticServices.sequenceBuilder()
    .subAgents(classifierAgent, summarizerAgent, tagExtractorAgent)
    .outputKey("tags")
    .build();

// Invoke
Map<String, Object> result = pipeline.invoke(Map.of("document", rawDocumentText));
String tags = (String) result.get("tags");
```

---

## 2. Parallel Fan-Out / Fan-In

### 2.1 Independent Parallel Agents

```java
// Analyze a product from multiple expert perspectives simultaneously
UntypedAgent marketAnalystAgent = AgenticServices.agentBuilder()
    .chatModel(model)
    .description("Performs market analysis for a product")
    .userMessage("Perform market analysis for: {{product}}")
    .outputKey("market_analysis")
    .build();

UntypedAgent technicalReviewerAgent = AgenticServices.agentBuilder()
    .chatModel(model)
    .description("Reviews technical feasibility of a product")
    .userMessage("Review technical feasibility of: {{product}}")
    .outputKey("technical_review")
    .build();

UntypedAgent competitorAnalystAgent = AgenticServices.agentBuilder()
    .chatModel(model)
    .description("Analyzes competitor landscape for a product")
    .userMessage("Analyze competitors for: {{product}}")
    .outputKey("competitor_analysis")
    .build();

// Wire with custom result combiner
UntypedAgent productResearcher = AgenticServices
    .parallelBuilder(UntypedAgent.class)
    .subAgents(marketAnalystAgent, technicalReviewerAgent, competitorAnalystAgent)
    .executor(Executors.newFixedThreadPool(3))
    .outputKey("full_report")
    .output(scope -> {
        String market = scope.readState("market_analysis", "");
        String tech = scope.readState("technical_review", "");
        String competitor = scope.readState("competitor_analysis", "");
        return "Market: " + market + "\nTechnical: " + tech + "\nCompetitors: " + competitor;
    })
    .build();
```

### 2.2 Parallel Mapper (Same Agent, Multiple Items)

```java
// Apply the same agent to each item in a collection in parallel
UntypedAgent horoscopeAgent = AgenticServices.agentBuilder()
    .chatModel(model)
    .description("Generates a personalized horoscope for a person")
    .userMessage("Generate a horoscope for {{person.name}}, born {{person.birthdate}}")
    .outputKey("horoscope")
    .build();

UntypedAgent batchHoroscope = AgenticServices
    .parallelMapperBuilder(UntypedAgent.class)
    .subAgents(horoscopeAgent)
    .itemsProvider("persons")  // key in AgenticScope containing List<Person>
    .executor(Executors.newFixedThreadPool(5))
    .build();

batchHoroscope.invoke(Map.of("persons", List.of(person1, person2, person3)));
```

---

## 3. Loop / Iterative Refinement

```java
// Write → Score → Rewrite loop until quality threshold
UntypedAgent writerAgent = AgenticServices.agentBuilder()
    .chatModel(model)
    .description("Writes a marketing copy draft")
    .userMessage("Write marketing copy for: {{brief}}. Previous feedback: {{feedback}}")
    .outputKey("draft")
    .build();

UntypedAgent scorerAgent = AgenticServices.agentBuilder()
    .chatModel(model)
    .description("Scores marketing copy quality from 0.0 to 1.0 and provides feedback")
    .userMessage("""
        Score this marketing copy from 0.0 to 1.0.
        Respond with JSON: {"score": 0.8, "feedback": "needs more call-to-action"}
        Copy: {{draft}}
        """)
    .outputKey("score_json")
    .tools(new ScoringTools())  // parses score_json and writes "score" + "feedback" to scope
    .build();

UntypedAgent refinementLoop = AgenticServices.loopBuilder()
    .subAgents(writerAgent, scorerAgent)
    .maxIterations(5)
    .exitCondition(scope -> scope.readState("score", 0.0) >= 0.85)
    .outputKey("draft")
    .build();
```

---

## 4. Conditional / Hub-and-Spoke

### 4.1 Imperative (Programmatic)

```java
// Domain router: classify first, then route to specialist
UntypedAgent orchestrator = AgenticServices.conditionalBuilder()
    .subAgents(
        scope -> "orders".equals(scope.readState("domain", "")),
        orderAgent)
    .subAgents(
        scope -> "products".equals(scope.readState("domain", "")),
        productAgent)
    .subAgents(
        scope -> "recipes".equals(scope.readState("domain", "")),
        recipeAgent)
    .build();

// Classify domain before routing (e.g. with a lightweight LLM call or regex)
scope.writeState("domain", classifyDomain(userMessage));
scope.writeState("request", userMessage);
orchestrator.invoke(scope.asMap());
```

### 4.2 Declarative (Annotation API)

```java
@ConditionalAgent(outputKey = "result",
    subAgents = { OrderAgent.class, ProductAgent.class, RecipeAgent.class })
interface DomainRouter {
    String route(@V("request") String request);

    @ActivationCondition(OrderAgent.class)
    static boolean routeToOrders(@V("domain") String domain) {
        return "orders".equals(domain);
    }

    @ActivationCondition(ProductAgent.class)
    static boolean routeToProducts(@V("domain") String domain) {
        return "products".equals(domain);
    }

    @ActivationCondition(RecipeAgent.class)
    static boolean routeToRecipes(@V("domain") String domain) {
        return "recipes".equals(domain);
    }
}

// Build
DomainRouter router = AgenticServices.createAgenticSystem(DomainRouter.class)
    .chatModel(model)
    .build();
```

---

## 5. Supervisor (LLM-Driven Planning)

The supervisor uses the LLM itself to decide which sub-agents to invoke.

```java
// Individual domain agents (the "spokes")
UntypedAgent transferAgent = AgenticServices.agentBuilder()
    .chatModel(gpt4oMini)
    .description("Transfers money between accounts. Required: source account, target account, amount, currency.")
    .userMessage("{{request}}")
    .outputKey("transfer_result")
    .tools(new TransferTools())
    .build();

UntypedAgent exchangeAgent = AgenticServices.agentBuilder()
    .chatModel(gpt4oMini)
    .description("Converts currency amounts. Required: amount, source currency, target currency.")
    .userMessage("{{request}}")
    .outputKey("exchange_result")
    .tools(new ExchangeTools())
    .build();

UntypedAgent balanceAgent = AgenticServices.agentBuilder()
    .chatModel(gpt4oMini)
    .description("Returns the current balance for an account. Required: account ID.")
    .userMessage("{{request}}")
    .outputKey("balance_result")
    .tools(new BalanceTools())
    .build();

// Supervisor with LLM-driven planning (use a capable model for planning)
SupervisorAgent bankSupervisor = AgenticServices.supervisorBuilder()
    .chatModel(gpt4o)  // use a capable model for the planner
    .subAgents(transferAgent, exchangeAgent, balanceAgent)
    .responseStrategy(SupervisorResponseStrategy.SUMMARY)  // or LAST / SCORED
    .supervisorContext("""
        You are a bank supervisor AI.
        Policies: always use USD for cross-currency transfers.
        Prefer internal tools when possible.
        """)
    .build();

// Invoke with natural language
String result = bankSupervisor.invoke("Transfer 100 EUR from account A-123 to account B-456");
```

**Response strategies**:
- `LAST` — return the final agent's output (default, cheapest)
- `SUMMARY` — LLM synthesizes a summary of all agent outputs
- `SCORED` — score both outputs and return the best (most expensive)

---

## 6. Custom Planner

For fully custom orchestration logic not fitting any built-in pattern.

```java
public class DocumentWorkflowPlanner implements Planner {

    @Override
    public void init(InitPlanningContext context) {
        // context.subagents() lists available agents by name
    }

    @Override
    public Action nextAction(PlanningContext context) {
        AgenticScope scope = context.agenticScope();

        // Read current state
        String stage = scope.readState("stage", "classify");

        return switch (stage) {
            case "classify" -> Action.call(classifierAgent);
            case "summarize" -> Action.call(summarizerAgent);
            case "extract" -> Action.call(tagExtractorAgent);
            case "done" -> Action.done();
            default -> Action.done();
        };
    }
}

// Wire
UntypedAgent workflow = AgenticServices.plannerBuilder()
    .subAgents(classifierAgent, summarizerAgent, tagExtractorAgent)
    .outputKey("result")
    .planner(DocumentWorkflowPlanner::new)
    .build();
```

---

## 7. MCP Gateway Pattern

Expose domain agents as MCP servers; orchestrator discovers them via `McpToolProvider`.

```java
// Orchestrator side: connect to multiple domain MCP servers
McpClient ordersClient = DefaultMcpClient.builder()
    .key("orders")
    .transport(StreamableHttpMcpTransport.builder()
        .url("http://orders-service:8080/mcp")
        .build())
    .build();

McpClient productsClient = DefaultMcpClient.builder()
    .key("products")
    .transport(StreamableHttpMcpTransport.builder()
        .url("http://products-service:8080/mcp")
        .build())
    .build();

McpToolProvider mcpProvider = McpToolProvider.builder()
    .mcpClients(ordersClient, productsClient)
    .toolNameMapper((client, spec) -> client.key() + "_" + spec.name())
    .failIfOneServerFails(false)
    .build();

// Wire into AI Service
interface PlatformOrchestrator {
    @SystemMessage("""
        You are a platform assistant with access to orders and product tools.
        Always use the most specific tool available.
        """)
    String chat(@MemoryId String userId, @UserMessage String message);
}

PlatformOrchestrator orchestrator = AiServices.builder(PlatformOrchestrator.class)
    .chatModel(model)
    .toolProvider(mcpProvider)
    .executeToolsConcurrently()  // dispatch parallel tool calls concurrently
    .chatMemoryProvider(id -> TokenWindowChatMemory.builder()
        .id(id).maxTokens(8000, estimator).build())
    .build();
```

---

## 8. AgenticScope and TypedKeys

### 8.1 TypedKey — Type-Safe State

```java
// Define typed keys once (in a shared constants class)
public final class AgentKeys {
    public static class UserRequest implements TypedKey<String> {}

    public static class DomainCategory implements TypedKey<String> {
        @Override public String defaultValue() { return "unknown"; }
    }

    public static class QualityScore implements TypedKey<Double> {
        @Override public Double defaultValue() { return 0.0; }
    }

    public static class ProcessingStage implements TypedKey<String> {
        @Override public String defaultValue() { return "start"; }
    }
}

// Use in agent annotations
@Agent(typedOutputKey = AgentKeys.QualityScore.class)
interface QualityScorerAgent {
    @SystemMessage("Score the content quality from 0.0 to 1.0")
    @UserMessage("Score: {{content}}")
    Double score(@K(AgentKeys.UserRequest.class) String content);
}

// Read from scope
AgenticScope scope = ...; // provided by the agentic system
double score = scope.readState(new AgentKeys.QualityScore()); // typed, no cast
```

### 8.2 Persisting AgenticScope

```java
// Custom scope store (e.g. Redis for distributed systems)
class RedisAgenticScopeStore implements AgenticScopeStore {
    // Implement store/load/evict for distributed agent state
}

AgenticScopePersister.setStore(new RedisAgenticScopeStore());

// Evict scope after workflow completion
AgenticScopeAccess.evictAgenticScope(workflowId);
```

---

## 9. Memory in Agentic Workflows

```java
// Stateful agent with per-session memory
UntypedAgent conversationalAgent = AgenticServices.agentBuilder()
    .chatModel(model)
    .description("Conversational assistant with memory")
    .userMessage("{{message}}")
    .chatMemoryProvider(memoryId ->
        TokenWindowChatMemory.builder()
            .id(memoryId)
            .maxTokens(8000, new OpenAiTokenCountEstimator("gpt-4o"))
            .chatMemoryStore(persistentStore)
            .build()
    )
    .outputKey("response")
    .build();

// Agents can also read prior agents' conversation as context
UntypedAgent editor = AgenticServices.agentBuilder()
    .chatModel(model)
    .description("Edits content based on the writer's conversation")
    .userMessage("Edit this draft based on the following context: {{draft}}")
    .summarizedContext("writerAgent")  // auto-summarize writerAgent's conversation as context
    .outputKey("edited_draft")
    .build();
```

---

## 10. Declarative API

Annotation-based multi-agent system — no builder boilerplate.

```java
// Sequential pipeline as annotation
@SequentialAgent(outputKey = "final_report",
    subAgents = { DataCollectorAgent.class, AnalysisAgent.class, ReportWriterAgent.class })
interface ReportingPipeline {
    String generate(@V("topic") String topic);
}

// Parallel expert panel
@ParallelAgent(outputKey = "combined_analysis",
    subAgents = { MarketExpert.class, TechnicalExpert.class, LegalExpert.class })
interface ExpertPanel {
    String analyze(@V("proposal") String proposal);
}

// Build and use
ReportingPipeline pipeline = AgenticServices.createAgenticSystem(ReportingPipeline.class)
    .chatModel(model)
    .build();

String report = pipeline.generate("AI impact on e-commerce");
```

---

## 11. Streaming in Agents

```java
// Agent with streaming output
@Agent
interface StoryAgent {
    @SystemMessage("You are a creative writer.")
    @UserMessage("Write a short story about: {{topic}}")
    TokenStream generateStory(@V("topic") String topic);
}

StoryAgent agent = AgenticServices.agentBuilder(StoryAgent.class)
    .streamingChatModel(streamingModel)  // requires StreamingChatModel
    .build();

// Consume the stream
TokenStream stream = agent.generateStory("a robot learning to paint");
stream.onPartialResponse(token -> System.out.print(token))
      .onCompleteResponse(response -> System.out.println("\n[Done]"))
      .onError(e -> System.err.println("Error: " + e.getMessage()))
      .start();

// Note: in a sequential workflow, only the LAST agent can stream
```

---

## 12. Error Recovery

```java
// Per-agent error handler
UntypedAgent resilientAgent = AgenticServices.agentBuilder()
    .chatModel(model)
    .description("Resilient data fetcher")
    .userMessage("{{request}}")
    .outputKey("data")
    .errorHandler(errorContext -> {
        Throwable ex = errorContext.exception();
        if (ex instanceof RateLimitException) {
            // Retry after rate limit
            return ErrorRecoveryResult.retry();
        }
        if (ex instanceof PartialDataException partialEx) {
            // Return partial result instead of failing
            return ErrorRecoveryResult.result(partialEx.getPartialData());
        }
        // Re-throw anything else
        return ErrorRecoveryResult.throwException();
    })
    .build();
```

**`ErrorRecoveryResult` options**:
- `.throwException()` — re-throw (default; fails the workflow)
- `.retry()` — retry the current agent invocation
- `.result(value)` — return an alternative value and continue

---

## Quick Reference: Pattern Selection

```
Single LLM call with tools       → AiServices.builder()
Linear multi-step transformation → sequenceBuilder()
Independent parallel analysis    → parallelBuilder()
Batch processing (same agent)    → parallelMapperBuilder()
Repeated quality refinement      → loopBuilder()
Rule-based domain routing        → conditionalBuilder()
LLM-driven dynamic planning      → supervisorBuilder()
Complex custom orchestration     → plannerBuilder()
Microservice architecture        → McpToolProvider + AiServices
Low boilerplate / declarative    → @SequentialAgent / @ParallelAgent / @ConditionalAgent
```
