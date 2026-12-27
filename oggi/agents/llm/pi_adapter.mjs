// Uses only pi-ai's model transports. No agent tools, login or session store.
import { pathToFileURL } from "node:url";
import { existsSync, readFileSync } from "node:fs";
import path from "node:path";
import os from "node:os";

const roots = [process.env.OGGI_PI_AI_ROOT, path.join(os.homedir(), ".local/share/oggi/pi-ai")];
const install = path.join(os.homedir(), ".pi/agent/install");
try {
    const version = readFileSync(path.join(install, "current-version"), "utf8").trim();
    if (/^\d+\.\d+\.\d+$/.test(version)) roots.push(path.join(install, "releases", version));
} catch { /* Pi CLI is optional. */ }

function providerDirectory() {
    for (const root of roots.filter(Boolean)) {
        const dir = path.join(root, "node_modules/@earendil-works/pi-ai/dist/providers");
        if (existsSync(path.join(dir, "all.js"))) return dir;
    }
    throw new Error("Optional provider catalog unavailable. See the README for setup.");
}

async function run(request) {
    const dir = providerDirectory();
    if (request.action === "model_ids") {
        if (!/^[a-z0-9-]+$/.test(request.provider)) throw new Error("Unknown provider.");
        const entry = path.join(dir, request.provider + ".models.js");
        if (existsSync(entry)) {
            const catalog = await import(pathToFileURL(entry).href);
            const name = request.provider.toUpperCase().replaceAll("-", "_") + "_MODELS";
            if (catalog[name]) return Object.values(catalog[name]).map(m => m.id);
        }
        const {getBuiltinModels} = await import(pathToFileURL(path.join(dir, "all.js")).href);
        return getBuiltinModels(request.provider).map(m => m.id);
    }
    const {builtinModels, builtinProviders} = await import(pathToFileURL(path.join(dir, "all.js")).href);
    if (request.action === "catalog") {
        const providers = builtinProviders().filter(p => p.auth.apiKey && p.getModels().length);
        return Object.fromEntries(providers.map(p => [p.id, {
            label: p.name, models: p.getModels().map(m => m.id)
        }]));
    } else {
        const {provider, model: id, messages, key} = request;
        const models = builtinModels();
        if (!models.getProvider(provider)?.auth.apiKey) throw new Error("Unsupported chat provider.");
        const model = models.getModel(provider, id);
        if (!model) throw new Error("Choose a catalog model for this provider.");
        if (request.action === "effort_levels") {
            const {getSupportedThinkingLevels} = await import(pathToFileURL(path.join(dir, "../models.js")).href);
            return getSupportedThinkingLevels(model);
        }
        const toolNames = new Map();
        const history = messages.slice(1).map(msg => {
            for (const call of msg.tool_calls ?? []) toolNames.set(call.id, call.function.name);
            if (msg._replay) return msg._replay;
            if (msg.role === "tool") return {role:"toolResult", toolCallId:msg.tool_call_id,
                toolName:toolNames.get(msg.tool_call_id), content:[{type:"text", text:msg.content}], isError:false, timestamp:0};
            if (msg.role === "assistant") return {role:"assistant", content:[{type:"text", text:msg.content}],
                provider, api:model.api, model:id, timestamp:0, stopReason:"stop"};
            return {role:msg.role, content:msg.content, timestamp:0};
        });
        const context = {systemPrompt: messages[0].content, messages:history};
        if (request.tools?.length) context.tools = request.tools;
        let cacheReported = false, inputReported = false, outputReported = false;
        function observeEvent(event) {
            const usage = event?.usage ?? event?.message?.usage ?? event?.response?.usage ?? event?.usageMetadata;
            if (!usage) return;
            inputReported ||= [usage.input_tokens, usage.prompt_tokens, usage.promptTokenCount,
                usage.inputTokens].some(Number.isFinite);
            outputReported ||= [usage.output_tokens, usage.completion_tokens, usage.candidatesTokenCount,
                usage.outputTokens].some(Number.isFinite);
            if ([usage.cache_read_input_tokens, usage.prompt_cache_hit_tokens, usage.cached_tokens,
                usage.input_tokens_details?.cached_tokens, usage.prompt_tokens_details?.cached_tokens,
                usage.cachedContentTokenCount, usage.cacheReadInputTokens].some(Number.isFinite)) cacheReported = true;
        }
        const result = await models.completeSimple(model, context,
            { ...(key ? {apiKey:key} : {}), onProviderStreamEvent:observeEvent,
              ...(request.effort && request.effort !== "default" ? {reasoning:request.effort} : {}), maxTokens:Math.min(model.maxTokens || 4096,4096), signal:AbortSignal.timeout(85000) });
        if (["error","aborted"].includes(result.stopReason)) {
            // SDK errors may contain request URLs, headers or credential material.
            const message = String(result.errorMessage ?? "");
            if (request.tools?.length && /\b(400|404|422)\b/.test(message) && /\btools?\b|function.calling/i.test(message)
                && /not support|unsupported|not allowed|unknown (field|parameter)|unrecognized/i.test(message)) {
                return {toolsUnsupported:true};
            }
            const code = String(result.errorMessage ?? "").match(/\b[45]\d\d\b/)?.[0];
            throw new Error("Provider request failed" + (code ? " (HTTP " + code + ")" : "") + ". Check credentials, model access and provider settings.");
        }
        // The SDK also supplies zeroes for omitted metrics. Count an explicit zero or a measured hit/write.
        const usage = {};
        if (inputReported || result.usage?.input) usage.input = result.usage?.input;
        if (outputReported || result.usage?.output) usage.output = result.usage?.output;
        if (cacheReported || result.usage?.cacheRead || result.usage?.cacheWrite) {
            usage.cacheRead = result.usage?.cacheRead;
            usage.cacheWrite = result.usage?.cacheWrite;
        }
        const activity = result.content.filter(b => b.type === "thinking" && !b.redacted && b.thinking)
            .map(b => b.thinking);
        if (result.content.some(b => b.type === "toolCall")) {
            return {assistant:result, usage, activity};
        }
        return {text: result.content.filter(b => b.type === "text").map(b => b.text).join(""), usage, activity};
    }
}

try {
    process.stdout.write(JSON.stringify(await run(JSON.parse(readFileSync(0, "utf8")))));
} catch (error) {
    process.stderr.write(error.message);
    process.exitCode = 1;
}
