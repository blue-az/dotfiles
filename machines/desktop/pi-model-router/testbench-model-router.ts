import { execFile } from "node:child_process";
import { promisify } from "node:util";
import type { ExtensionAPI, ExtensionContext, ModelRoute } from "@earendil-works/pi-coding-agent";

const execFileAsync = promisify(execFile);
const ROUTER_PROVIDER = "testbench-route";
const REMOTE = "testbench";
const REMOTE_ACTIVATOR = "/home/eftb/.local/bin/pi-testbench-activate";

interface RouteProfile {
  id: string;
  name: string;
  managerProfile: string;
  physicalProvider: string;
  physicalModel: string;
  contextWindow: number;
  maxTokens: number;
  reasoning: boolean;
}

const ROUTES: RouteProfile[] = [
  {
    id: "qwen3.6-35b-gpu0-64k",
    name: "Qwen3.6 35B · GPU 0 only · 64K · exclusive",
    managerProfile: "qwen35-gpu0-64k",
    physicalProvider: "testbench",
    physicalModel: "qwen3.6-35b-interactive-ctx64k-gpu0:latest",
    contextWindow: 65_536,
    maxTokens: 4_096,
    reasoning: true,
  },
  {
    id: "qwen3.6-35b-gpu1-64k",
    name: "Qwen3.6 35B · GPU 1 only · 64K · exclusive",
    managerProfile: "qwen35-gpu1-64k",
    physicalProvider: "testbench",
    physicalModel: "qwen3.6-35b-interactive-ctx64k-gpu1:latest",
    contextWindow: 65_536,
    maxTokens: 4_096,
    reasoning: true,
  },
  {
    id: "qwen3.6-35b-dual-512k",
    name: "Qwen3.6 35B · dual GPU · 512K · exclusive",
    managerProfile: "qwen35-dual-512k",
    physicalProvider: "testbench-router",
    physicalModel: "qwen3.6-35b-dual-512k",
    contextWindow: 524_288,
    maxTokens: 4_096,
    reasoning: true,
  },
  {
    id: "qwen3.8-27b-gpu0-64k",
    name: "Qwen3.8 27B · GPU 0 only · 64K · exclusive",
    managerProfile: "qwen38-gpu0-64k",
    physicalProvider: "testbench-gpu0",
    physicalModel: "qwen3.8-27b-64k:latest",
    contextWindow: 65_536,
    maxTokens: 4_096,
    reasoning: false,
  },
  {
    id: "qwen3.8-27b-gpu1-64k",
    name: "Qwen3.8 27B · GPU 1 only · 64K · exclusive",
    managerProfile: "qwen38-gpu1-64k",
    physicalProvider: "testbench-gpu1",
    physicalModel: "qwen3.8-27b-64k:latest",
    contextWindow: 65_536,
    maxTokens: 4_096,
    reasoning: false,
  },
  {
    id: "qwen3.8-27b-dual-512k",
    name: "Qwen3.8 27B · dual GPU · 512K · exclusive",
    managerProfile: "qwen38-dual-512k",
    physicalProvider: "testbench-router",
    physicalModel: "qwen3.8-27b-dual-512k",
    contextWindow: 524_288,
    maxTokens: 4_096,
    reasoning: false,
  },
];

const directProfile = new Map<string, string>();
for (const route of ROUTES) {
  directProfile.set(`${route.physicalProvider}/${route.physicalModel}`, route.managerProfile);
}

async function prepare(profile: string): Promise<void> {
  const { stdout, stderr } = await execFileAsync(
    "ssh",
    ["-o", "BatchMode=yes", "-o", "ConnectTimeout=5", REMOTE, REMOTE_ACTIVATOR, profile],
    { timeout: 120_000, maxBuffer: 64 * 1024 },
  );
  let result: { ready?: boolean; cleared?: boolean; error?: string };
  try {
    result = JSON.parse(stdout.trim());
  } catch {
    throw new Error(`TestBench activation returned invalid status: ${stderr || stdout}`);
  }
  if (result.error || !(result.ready || result.cleared)) {
    throw new Error(`TestBench activation failed: ${result.error ?? stderr ?? stdout}`);
  }
}

function notify(ctx: ExtensionContext, message: string, level: "info" | "warning" | "error" = "info") {
  if (ctx.hasUI) ctx.ui.notify(message, level);
}

function registerGpuProvider(pi: ExtensionAPI, name: string, gpu: 0 | 1) {
  pi.registerProvider(name, {
    name: `TestBench GPU ${gpu}`,
    baseUrl: `http://127.0.0.1:${gpu === 0 ? 11443 : 11444}/v1`,
    api: "openai-completions",
    apiKey: "ollama",
    compat: {
      supportsDeveloperRole: false,
      supportsReasoningEffort: false,
    },
    models: [
      {
        id: "qwen3.8-27b-64k:latest",
        name: `Qwen3.8 27B · GPU ${gpu} only · 64K`,
        reasoning: false,
        cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 },
        contextWindow: 65_536,
        maxTokens: 4_096,
        input: ["text"],
      },
    ],
  });
}

function registerRouterProvider(pi: ExtensionAPI) {
  pi.registerProvider("testbench-router", {
    name: "TestBench llama.cpp router",
    baseUrl: "http://127.0.0.1:18091/v1",
    api: "openai-completions",
    apiKey: "ollama",
    compat: {
      supportsDeveloperRole: false,
      supportsReasoningEffort: false,
    },
    models: [
      {
        id: "qwen3.6-35b-dual-512k",
        name: "Qwen3.6 35B · dual GPU · 512K",
        reasoning: true,
        contextWindow: 524_288,
        maxTokens: 4_096,
        input: ["text"],
      },
      {
        id: "qwen3.8-27b-dual-512k",
        name: "Qwen3.8 27B · dual GPU · 512K",
        reasoning: false,
        contextWindow: 524_288,
        maxTokens: 4_096,
        input: ["text"],
        cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 },
      },
    ],
  });
}

export default function (pi: ExtensionAPI) {
  registerGpuProvider(pi, "testbench-gpu0", 0);
  registerGpuProvider(pi, "testbench-gpu1", 1);
  registerRouterProvider(pi);

  for (const route of ROUTES) {
    pi.registerVirtualModel({
      provider: ROUTER_PROVIDER,
      id: route.id,
      name: route.name,
      thinkingLevels: route.reasoning ? ["off", "medium"] : ["off"],
      contextWindow: route.contextWindow,
      maxTokens: route.maxTokens,
      input: ["text"],
      async route(request, ctx): Promise<ModelRoute> {
        await prepare(route.managerProfile);
        const model = ctx.modelRegistry.find(route.physicalProvider, route.physicalModel);
        if (!model) {
          throw new Error(`Physical route ${route.physicalProvider}/${route.physicalModel} is not configured`);
        }
        return { model, thinkingLevel: request.thinkingLevel };
      },
    });
  }

  pi.on("model_select", async (event, ctx) => {
    const key = `${event.model.provider}/${event.model.id}`;
    const next = event.model.provider === ROUTER_PROVIDER
      ? ROUTES.find((route) => route.id === event.model.id)?.managerProfile
      : directProfile.get(key);
    const previous = event.previousModel
      ? directProfile.get(`${event.previousModel.provider}/${event.previousModel.id}`)
        ?? (event.previousModel.provider === ROUTER_PROVIDER
          ? ROUTES.find((route) => route.id === event.previousModel?.id)?.managerProfile
          : undefined)
      : undefined;

    if (next) {
      try {
        await prepare(next);
        notify(ctx, "TestBench GPU resources prepared for the selected local model; its request will load the profile.");
      } catch (error) {
        notify(ctx, `TestBench could not prepare the selected model: ${String(error)}`, "error");
      }
    } else if (previous) {
      try {
        await prepare("clear");
        notify(ctx, "TestBench local model unloaded; GPU cards are clear.");
      } catch (error) {
        notify(ctx, `TestBench could not clear the local model: ${String(error)}`, "error");
      }
    }
  });
}
