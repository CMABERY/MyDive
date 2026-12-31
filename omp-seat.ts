import type { AssistantMessage } from "@oh-my-pi/pi-ai";
import type { ExtensionAPI, ExtensionContext, ToolCallEvent } from "@oh-my-pi/pi-coding-agent";

const PROGRAM = process.env.MYDIVE_PROGRAM ?? "/home/cmabery/mydive/mydive";

type GateResult = { code: number; stdout: string; stderr: string };

function question(stdout: string): string | undefined {
	if (!stdout.trim()) return undefined;
	try {
		const hook = JSON.parse(stdout).hookSpecificOutput;
		if (hook?.permissionDecision !== "ask" || typeof hook.permissionDecisionReason !== "string") {
			throw new Error("missing approval question");
		}
		return hook.permissionDecisionReason;
	} catch (error) {
		throw new Error(`MyDive returned an invalid gate response: ${String(error)}`);
	}
}

async function gate(pi: ExtensionAPI, event: ToolCallEvent, ctx: ExtensionContext): Promise<GateResult> {
	const isBash = event.toolName === "bash";
	const input = isBash
		? { command: event.input.command }
		: { file_path: "path" in event.input ? event.input.path : "" };
	return await pi.exec(PROGRAM, [
		"gate",
		JSON.stringify({
			session_id: ctx.sessionManager.getSessionId(),
			tool_name: isBash ? "Bash" : "Read",
			tool_input: input,
		}),
	], { timeout: 15_000 });
}

export default function myDive(pi: ExtensionAPI) {
	pi.setLabel(`MyDive · ${process.env.MYDIVE_OMP_PROFILE ?? "omp"}`);
	let sequence = 0;
	let currentTurn = "";

	pi.on("session_start", async (_event, ctx) => {
		if (ctx.agent.kind !== "main") return;
		process.env.CLAUDE_CODE_SESSION_ID = ctx.sessionManager.getSessionId();
		await pi.setActiveTools(["read", "bash"]);
	});

	pi.on("input", async (event, ctx) => {
		if (event.source === "extension") return undefined;
		currentTurn = `omp-${Date.now()}-${++sequence}`;
		const result = await pi.exec(PROGRAM, [
			"glance",
			JSON.stringify({ session_id: ctx.sessionManager.getSessionId(), prompt: event.text, prompt_id: currentTurn }),
		], { timeout: 15_000 });
		if (result.code !== 0) {
			ctx.ui.notify(`MyDive could not read the current tab: ${result.stderr.trim() || result.stdout.trim()}`, "warning");
			return { text: event.text };
		}
		return { text: event.text + (result.stdout.trim() ? `\n\n${result.stdout.trim()}` : "") };
	});

	pi.on("agent_end", async (event, ctx) => {
		if (ctx.agent.kind !== "main") return;
		const last = event.messages.findLast((message): message is AssistantMessage => message.role === "assistant");
		const text = last
			? last.content.flatMap(block => block.type === "text" ? [block.text] : []).join("\n").trim()
			: "";
		if (!text) return;
		const result = await pi.exec(PROGRAM, [
			"done",
			ctx.sessionManager.getSessionId(),
			JSON.stringify({ last_assistant_message: text, prompt_id: currentTurn }),
		], { timeout: 15_000 });
		if (result.code !== 0) {
			ctx.ui.notify(`MyDive could not record this reply: ${result.stderr.trim() || result.stdout.trim()}`, "warning");
		}
	});

	pi.on("tool_call", async (event, ctx) => {
		if (event.toolName !== "bash" && event.toolName !== "read") {
			return { block: true, reason: "MyDive's omp seat uses only bash for one plain mydive command and read for its pictures or web links." };
		}
		const result = await gate(pi, event, ctx);
		if (result.code !== 0) {
			return { block: true, reason: result.stderr.trim() || result.stdout.trim() || `MyDive's gate exited ${result.code}; nothing ran.` };
		}
		const prompt = question(result.stdout);
		if (prompt === undefined) return undefined;
		if (!ctx.hasUI) {
			return { block: true, reason: "Not sent. MyDive needs omp's interactive Yes or No; run this seat in the TUI." };
		}
		const approved = await ctx.ui.confirm("MyDive: send this draft?", prompt);
		return approved
			? undefined
			: { block: true, reason: "Not sent. You chose No; the draft stays in its box. Do not ask again for the same wording unless the user does." };
	});
}
