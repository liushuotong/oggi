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

async function runtime() {
    for (const root of roots.filter(Boolean)) {
        const entry = path.join(root, "node_modules/@earendil-works/pi-ai/dist/providers/all.js");
        if (!existsSync(entry)) continue;
        const { builtinProviders, builtinModels } = await import(pathToFileURL(entry).href);
        return { providers: builtinProviders().filter(p => p.auth.apiKey && p.getModels().length), models: builtinModels() };
    }
    throw new Error("Install @earendil-works/pi-ai@1.8.0 in the documented runtime directory.");
}

try {
    const {providers, models} = await runtime();
    const request = JSON.parse(readFileSync(0, "utf8"));
    if (request.action === "catalog") {
        const catalog = Object.fromEntries(providers.map(p => [p.id, {
            label: p.name, models: p.getModels().map(m => m.id)
        }]));
        process.stdout.write(JSON.stringify(catalog));
    } else {
        const {provider, model: id, messages, key} = request;
        if (!providers.some(p => p.id === provider)) throw new Error("Unsupported chat provider.");
        const model = models.getModel(provider, id);
        if (!model) throw new Error("Choose a catalog model for this provider.");
        const history = messages.slice(1).map(({role, content}) => role === "assistant"
            ? {role, content: [{type:"text", text:content}], provider, api:model.api, model:id, timestamp:Date.now(), stopReason:"stop"}
            : {role, content, timestamp:Date.now()});
        const result = await models.completeSimple(model, {systemPrompt: messages[0].content, messages:history},
            { ...(key ? {apiKey:key} : {}), maxTokens:Math.min(model.maxTokens || 4096,4096), signal:AbortSignal.timeout(85000) });
        if (["error","aborted"].includes(result.stopReason)) {
            // SDK errors may contain request URLs, headers or credential material.
            const code = String(result.errorMessage ?? "").match(/\b[45]\d\d\b/)?.[0];
            throw new Error("Provider request failed" + (code ? " (HTTP " + code + ")" : "") + ". Check credentials, model access and provider settings.");
        }
        process.stdout.write(JSON.stringify(result.content.filter(b => b.type === "text").map(b => b.text).join("")));
    }
} catch (error) {
    process.stderr.write(error.message);
    process.exitCode = 1;
}
