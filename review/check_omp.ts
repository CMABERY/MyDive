import { describe, expect, test } from "bun:test";
import type { ExtensionAPI, ExtensionContext, InputEventResult, ToolCallEventResult } from "@oh-my-pi/pi-coding-agent";
import myDive from "../omp-seat";

type Reply = { code: number; stdout: string; stderr: string };
type Result = InputEventResult | ToolCallEventResult | void;
type Handler = (event: { type: string }, ctx: ExtensionContext) => Promise<Result>;

function rig() {
	const handlers = new Map<string, Handler>();
	const calls: { command: string; args: string[] }[] = [];
	const replies: Reply[] = [];
	const notices: string[] = [];
	let tools: string[] = [];
	let confirmed = 0;
	let answer = true;
	let label = "";
	const pi = {
		setLabel: (value: string) => { label = value; },
		on: (name: string, handler: Handler) => handlers.set(name, handler),
		setActiveTools: async (names: string[]) => { tools = names; },
		exec: async (command: string, args: string[]) => {
			calls.push({ command, args });
			return replies.shift() ?? { code: 0, stdout: "", stderr: "" };
		},
	};
	const ctx = {
		agent: { kind: "main" },
		hasUI: true,
		sessionManager: { getSessionId: () => "omp-session" },
		ui: {
			confirm: async () => { confirmed++; return answer; },
			notify: (message: string) => notices.push(message),
		},
	};
	// These test doubles deliberately implement only the extension surface MyDive consumes.
	myDive(pi as unknown as ExtensionAPI);
	return {
		handlers, calls, replies, notices,
		ctx: ctx as unknown as ExtensionContext,
		set answer(value: boolean) { answer = value; },
		get confirmed() { return confirmed; },
		get tools() { return tools; },
		get label() { return label; },
	};
}

describe("MyDive omp seat", () => {
	test("the extension identifies the active omp profile", () => {
		for (const profile of ["omp-ds", "omp-kimi", "omp-gemini"]) {
			process.env.MYDIVE_OMP_PROFILE = profile;
			expect(rig().label).toBe(`MyDive · ${profile}`);
		}
		delete process.env.MYDIVE_OMP_PROFILE;
	});

	test("session start binds the MyDive seat and native tools", async () => {
		const r = rig();
		await r.handlers.get("session_start")!({ type: "session_start" }, r.ctx);
		expect(r.tools).toEqual(["read", "bash"]);
		expect(process.env.CLAUDE_CODE_SESSION_ID).toBe("omp-session");
	});

	test("input records the raw words and appends the current tab context", async () => {
		const r = rig();
		r.replies.push({ code: 0, stdout: "[What MyDive can see right now.]\nblue is beside us\n", stderr: "" });
		const result = await r.handlers.get("input")!({ type: "input", text: "draft this", source: "interactive" } as { type: string }, r.ctx) as InputEventResult;
		expect(result.text).toBe("draft this\n\n[What MyDive can see right now.]\nblue is beside us");
		expect(JSON.parse(r.calls[0].args[1])).toEqual({ session_id: "omp-session", prompt: "draft this", prompt_id: expect.any(String) });
		expect(r.calls[0].args[0]).toBe("glance");
	});

	test("agent end returns the reply with its original input id", async () => {
		const r = rig();
		await r.handlers.get("input")!({ type: "input", text: "discuss this", source: "interactive" } as { type: string }, r.ctx);
		await r.handlers.get("agent_end")!({ type: "agent_end", messages: [
			{ role: "assistant", content: [{ type: "text", text: "Kimi here." }] },
		] } as { type: string }, r.ctx);
		const submitted = JSON.parse(r.calls[0].args[1]);
		expect(r.calls[1].args.slice(0, 2)).toEqual(["done", "omp-session"]);
		expect(JSON.parse(r.calls[1].args[2])).toEqual({ last_assistant_message: "Kimi here.", prompt_id: submitted.prompt_id });
	});

	test("an ordinary MyDive command runs without a confirmation", async () => {
		const r = rig();
		const result = await r.handlers.get("tool_call")!({ type: "tool_call", toolName: "bash", input: { command: "mydive jobs" } } as { type: string }, r.ctx);
		expect(result).toBeUndefined();
		expect(r.confirmed).toBe(0);
		expect(JSON.parse(r.calls[0].args[1]).tool_input).toEqual({ command: "mydive jobs" });
	});

	test("Yes permits the exact send whose draft was fingerprinted", async () => {
		const r = rig();
		r.replies.push({ code: 0, stdout: JSON.stringify({ hookSpecificOutput: { permissionDecision: "ask", permissionDecisionReason: "Send this to blue?\n\nCompare two options." } }), stderr: "" });
		const result = await r.handlers.get("tool_call")!({ type: "tool_call", toolName: "bash", input: { command: "mydive send blue" } } as { type: string }, r.ctx);
		expect(result).toBeUndefined();
		expect(r.confirmed).toBe(1);
	});

	test("No blocks execution and leaves the draft for the user", async () => {
		const r = rig();
		r.answer = false;
		r.replies.push({ code: 0, stdout: JSON.stringify({ hookSpecificOutput: { permissionDecision: "ask", permissionDecisionReason: "Send this to blue?" } }), stderr: "" });
		const result = await r.handlers.get("tool_call")!({ type: "tool_call", toolName: "bash", input: { command: "mydive send blue" } } as { type: string }, r.ctx) as ToolCallEventResult;
		expect(result.block).toBe(true);
		expect(result.reason).toContain("draft stays in its box");
		expect(r.confirmed).toBe(1);
	});

	test("read forwards omp's path and unexpected tools fail closed", async () => {
		const r = rig();
		const read = await r.handlers.get("tool_call")!({ type: "tool_call", toolName: "read", input: { path: "https://example.com/spec" } } as { type: string }, r.ctx);
		expect(read).toBeUndefined();
		expect(JSON.parse(r.calls[0].args[1]).tool_input).toEqual({ file_path: "https://example.com/spec" });
		const blocked = await r.handlers.get("tool_call")!({ type: "tool_call", toolName: "edit", input: { path: "notes.txt" } } as { type: string }, r.ctx) as ToolCallEventResult;
		expect(blocked.block).toBe(true);
		expect(r.calls).toHaveLength(1);
	});

	test("gate errors and non-interactive sends cannot silently run", async () => {
		const r = rig();
		r.replies.push(
			{ code: 2, stdout: "", stderr: "Only one plain mydive command" },
			{ code: 0, stdout: JSON.stringify({ hookSpecificOutput: { permissionDecision: "ask", permissionDecisionReason: "Send?" } }), stderr: "" },
		);
		const failed = await r.handlers.get("tool_call")!({ type: "tool_call", toolName: "bash", input: { command: "ls" } } as { type: string }, r.ctx);
		expect(failed).toEqual({ block: true, reason: "Only one plain mydive command" });
		const headless = await r.handlers.get("tool_call")!({ type: "tool_call", toolName: "bash", input: { command: "mydive send blue" } } as { type: string }, { ...r.ctx, hasUI: false }) as ToolCallEventResult;
		expect(headless.block).toBe(true);
		expect(r.confirmed).toBe(0);
	});
});
