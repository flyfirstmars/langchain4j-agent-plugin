# LangChain4j MCP Server — Reference

> **Version baseline**: community stdio server `1.18.0-beta28`; LangChain4j MCP client `1.18.1-beta28`; CDI-MCP `1.3.4`. The community server and CDI-MCP are separate release trains.

## 1. Dependency and capability matrix

| Path | Maven coordinates | Transport | MCP primitives |
|---|---|---|---|
| Community server | `dev.langchain4j:langchain4j-community-mcp-server:1.18.0-beta28` | stdio | `initialize`, `tools/list`, `tools/call` |
| CDI-MCP server | `dev.langchain4j.cdi.mcp:langchain4j-cdi-mcp-server:1.3.4` plus runtime extension | Streamable HTTP `/mcp` | tools, prompts, resources, subscriptions, framework request types |
| Quarkus MCP Server | Quarkus extension, pinned by its platform BOM | HTTP / supported extension transports | extension-defined full server surface |

The current LangChain4j client artifacts publish `1.18.1-beta28`, but the community server and community BOM currently publish `1.18.0-beta28`. Keep a community server as its own module/process; do not force its version to the client's beta version.

## 2. Community stdio server

### 2.1 Maven

```xml
<dependency>
    <groupId>dev.langchain4j</groupId>
    <artifactId>langchain4j-community-mcp-server</artifactId>
    <version>1.18.0-beta28</version>
</dependency>
```

### 2.2 Minimal entrypoint

```java
package com.example.mcp;

import dev.langchain4j.agent.tool.P;
import dev.langchain4j.agent.tool.Tool;
import dev.langchain4j.community.mcp.server.McpServer;
import dev.langchain4j.community.mcp.server.transport.StdioMcpServerTransport;
import dev.langchain4j.mcp.protocol.McpImplementation;

import java.util.List;

/**
 * Local MCP subprocess. stdout is reserved exclusively for JSON-RPC.
 */
public final class OrdersMcpServerMain {

    private OrdersMcpServerMain() {
    }

    public static void main(String[] args) throws Exception {
        McpImplementation serverInfo = new McpImplementation();
        serverInfo.setName("orders-mcp-server");
        serverInfo.setVersion("1.0.0");

        McpServer server = new McpServer(List.of(new OrderTools()), serverInfo);
        try (StdioMcpServerTransport transport =
                     new StdioMcpServerTransport(System.in, System.out, server)) {
            transport.awaitClose();
        }
    }

    static final class OrderTools {

        @Tool("Get the current status and delivery estimate for one order.")
        String getOrder(@P("Order ID in ORD-1234 format") String orderId) {
            if (!orderId.matches("ORD-\\d{4,}")) {
                return "Invalid order ID. Use the format ORD-1234.";
            }
            return "{\"id\":\"%s\",\"status\":\"PROCESSING\"}".formatted(orderId);
        }
    }
}
```

`StdioMcpServerTransport` uses `System.out` for JSON-RPC. Configure SLF4J/Logback and every direct diagnostic message to `System.err`; one ordinary stdout log line disconnects the client.

```xml
<appender name="STDERR" class="ch.qos.logback.core.ConsoleAppender">
    <target>System.err</target>
    <encoder>
        <pattern>%d{HH:mm:ss} %-5level %logger - %msg%n</pattern>
    </encoder>
</appender>
```

### 2.3 Runnable JAR and host configuration

```xml
<plugin>
    <groupId>org.apache.maven.plugins</groupId>
    <artifactId>maven-shade-plugin</artifactId>
    <executions>
        <execution>
            <phase>package</phase>
            <goals><goal>shade</goal></goals>
            <configuration>
                <transformers>
                    <transformer implementation="org.apache.maven.plugins.shade.resource.ManifestResourceTransformer">
                        <mainClass>com.example.mcp.OrdersMcpServerMain</mainClass>
                    </transformer>
                </transformers>
            </configuration>
        </execution>
    </executions>
</plugin>
```

```json
{
  "mcpServers": {
    "orders": {
      "command": "java",
      "args": ["-jar", "/opt/mcp/orders-mcp-server.jar"]
    }
  }
}
```

Use absolute executable/JAR paths. Put JVM flags before `-jar`. Give the subprocess a least-privilege OS identity and only the credentials required for its tools.

## 3. CDI-MCP Streamable HTTP server

### 3.1 Maven

For Quarkus or Helidon, add the build-compatible extension:

```xml
<dependency>
    <groupId>dev.langchain4j.cdi.mcp</groupId>
    <artifactId>langchain4j-cdi-mcp-server</artifactId>
    <version>1.3.4</version>
</dependency>
<dependency>
    <groupId>dev.langchain4j.cdi.mcp</groupId>
    <artifactId>langchain4j-cdi-mcp-build-compatible-ext</artifactId>
    <version>1.3.4</version>
</dependency>
```

For WildFly, Payara, GlassFish, or Liberty, replace the second dependency with `langchain4j-cdi-mcp-portable-ext:1.3.4`.

### 3.2 CDI bean examples

```java
package com.example.mcp;

import jakarta.enterprise.context.ApplicationScoped;
import org.mcp_java.annotations.prompts.Prompt;
import org.mcp_java.annotations.prompts.PromptArg;
import org.mcp_java.annotations.resources.Resource;
import org.mcp_java.annotations.tools.Tool;
import org.mcp_java.annotations.tools.ToolArg;

@ApplicationScoped
public class CatalogMcpSurface {

    @Tool(description = "Find a catalog item by its immutable SKU.")
    public String getItem(@ToolArg(description = "SKU, for example SKU-123") String sku) {
        return "{\"sku\":\"%s\",\"available\":true}".formatted(sku);
    }

    @Prompt(description = "Create a concise catalog-item summary.")
    public String summarizeItem(@PromptArg(description = "Catalog item text") String text) {
        return "Summarize this catalog item in three bullets:\n\n" + text;
    }

    @Resource(
            uri = "config://catalog",
            name = "Catalog configuration",
            mimeType = "application/json")
    public String catalogConfiguration() {
        return "{\"version\":\"1.0\"}";
    }
}
```

The extension discovers CDI beans and supplies the JAX-RS `/mcp` endpoint. Do not add a parallel controller that parses MCP JSON-RPC. The released `1.3.4` API uses `org.mcp_java.annotations.*`; do not mix these annotations with LangChain4j `dev.langchain4j.agent.tool.*`.

## 4. Verification scenarios

| Scenario | Expected proof |
|---|---|
| Stdio startup | Host launches the executable; `initialize`, `tools/list`, and `tools/call` succeed; captured stdout contains JSON-RPC only |
| Tool validation | Invalid model arguments return a safe, actionable tool error and never reach unsafe downstream operations |
| Authorization | A caller without the domain permission cannot discover or invoke restricted operations, even with a valid transport token |
| HTTP session | The proxy preserves `Mcp-Session-Id` and Streamable HTTP semantics across initialize, list, call, and termination |
| Prompts/resources | CDI-MCP prompt/resource discovery and a resource read succeed; subscription changes produce the expected notification behavior |
| Resilience | Timeout, cancellation, rate limit, and dependency failure result in bounded, redacted errors and a correlated audit record |
