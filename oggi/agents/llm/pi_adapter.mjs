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
    throw new Error("Install @earendil-works/pi-ai@1.8.0 in the documented runtime directory.");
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
        return {text: result.content.filter(b => b.type === "text").map(b => b.text).join(""), usage: result.usage ?? {}};
    }
}

try {
    process.stdout.write(JSON.stringify(await run(JSON.parse(readFileSync(0, "utf8")))));
} catch (error) {
    process.stderr.write(error.message);
    process.exitCode = 1;
}
