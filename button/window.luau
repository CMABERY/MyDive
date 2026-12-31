--!strict
-- MyDive buttons: two words to click in Tern's bottom bar.
--   MyDive   brings the one running MyDive beside the pane you are in. Click again and it goes back to its own tab.
--   New      asks first, then opens a new conversation in the same spot and closes the old one.
-- "MyDive: Go back" in the command palette reopens the conversation that New closed.
--
-- Every MyDive started here gets a conversation id made here. Tern records the command each pane was started
-- with, so only a pane whose command holds that id is ever moved or closed. A MyDive you opened yourself is
-- never touched. Nothing here types or sends anything.

local UBUNTU_HOME = "\\\\wsl.localhost\\Ubuntu-24.04\\home\\cmabery\\"
local DESK = UBUNTU_HOME .. "mydive\\desk"
local SAVED = UBUNTU_HOME .. ".claude\\projects\\-home-cmabery-mydive-desk\\" -- Claude's conversations from DESK
local TERN = (tern.getenv("LOCALAPPDATA") or "") .. "\\Programs\\Tern\\tern.com"
local STAY_UP_MS = 5000 -- a new MyDive has to last this long before the old one is closed

local busy_until = 0 -- a second click before this moment is ignored
local beside: number? = nil -- the pane MyDive was last opened next to

-- Kept in this plugin's data file: `now` is the conversation the buttons use, `before` is the one Go back
-- reopens, and `window` is the Tern window `now` was opened in.
local function kept(key: string): string?
	return tern.kv.get(key)
end

local function hold(ms: number)
	busy_until = tern.now() + ms
end

local function free(cx: WindowCx): boolean
	if tern.now() < busy_until then
		cx:toast("info", "One moment, MyDive is still opening or moving")
		return false
	end
	return true
end

-- The clock comes first, so an id can't come back even if the random part ever repeats.
local function new_id(): string
	local h = string.format("%08x", os.time() % 4294967296)
	for _ = 1, 24 do
		h = h .. string.format("%x", math.random(0, 15))
	end
	local head = string.sub(h, 1, 8) .. "-" .. string.sub(h, 9, 12) .. "-4" .. string.sub(h, 14, 16)
	return head .. "-a" .. string.sub(h, 18, 20) .. "-" .. string.sub(h, 21, 32)
end

-- Passes on the pane that was started with conversation `id`, or nil when it isn't running in this window.
-- When Tern can't say, it stops there, so nothing gets moved or closed on a guess.
local function find(id: string?, cx: WindowCx, found: (mine: PaneInfo?, cx: WindowCx) -> ())
	if id == nil then
		found(nil, cx)
		return
	end
	local function look(result: ProcessResult, fresh: WindowCx?)
		if fresh == nil then
			return
		end
		local readable, report = pcall(tern.json.decode, result.stdout)
		if result.status ~= 0 or not readable then
			fresh:toast("error", "Tern didn't say where MyDive is", "Nothing was moved or closed.")
			return
		end
		for _, pane in ipairs(report.panes) do
			if pane.exited == nil and string.find(table.concat(pane.args, " "), id, 1, true) then
				found(fresh.session:pane(pane.pane), fresh)
				return
			end
		end
		found(nil, fresh)
	end
	tern.process.run({ TERN, "inspect", "--json" }, { timeout_ms = 4000 }, look)
end

local function running(cx: WindowCx, pane: number): boolean
	local info = cx.session:pane(pane)
	return info ~= nil and info.exited == nil
end

-- Opens conversation `id` to the right of `spot`, with the command you would type yourself. Claude keeps a file
-- for a conversation that has been used, so the file decides between reopening it and starting it.
local function start(cx: WindowCx, spot: number?, id: string): number?
	local how = "--session-id "
	if tern.fs.exists(SAVED .. id .. ".jsonl") then
		how = "--resume "
	end
	local launch: Launch = { cwd = DESK, command = "mydive sit -- " .. how .. id }
	local pane: number? = nil
	if spot ~= nil then
		pane = cx.layout:split(spot, "right", launch, { focus = true })
	else
		pane = cx.layout:new_tab(launch)
	end
	if pane == nil then
		cx:toast("error", "Tern couldn't open a pane for MyDive here", "Nothing was changed.")
	else
		hold(STAY_UP_MS + 500)
	end
	return pane
end

-- Opens `id` when no MyDive of ours is running.
local function open(cx: WindowCx, here: number?, id: string)
	local was_now, was_before = kept("now"), kept("before")
	local pane = start(cx, here, id)
	if pane == nil then
		return
	end
	beside = here
	tern.kv.set("now", id)
	tern.kv.set("window", cx:window_key())
	if was_now ~= nil and was_now ~= id then
		tern.kv.set("before", was_now)
	end
	tern.timer(STAY_UP_MS, function(later)
		if later == nil or running(later, pane) then
			return
		end
		if was_now == id then -- it couldn't be reopened: the next click starts a new one, and Go back can retry this one
			tern.kv.set("now", nil)
			tern.kv.set("before", id)
		else
			tern.kv.set("now", was_now)
			tern.kv.set("before", was_before)
		end
		later:toast(
			"error",
			"MyDive closed again right after opening",
			"If its pane is still there, it says why."
		)
	end)
end

-- Opens `id` in the running MyDive's place. The running one is closed only once the new one has stayed up.
local function replace(cx: WindowCx, here: number?, id: string)
	local now = kept("now")
	find(now, cx, function(mine, fresh)
		if mine == nil then
			open(fresh, here, id)
			return
		end
		local spot = mine.pane
		if here ~= nil then
			local there = fresh.session:pane(here)
			if there ~= nil and there.tab ~= mine.tab then -- MyDive was put away, so the new one opens beside you
				spot = here
				beside = here
			end
		end
		local pane = start(fresh, spot, id)
		if pane == nil then
			return
		end
		tern.timer(STAY_UP_MS, function(later)
			if later == nil then
				return
			end
			if not running(later, pane) then
				later:toast("error", "The other MyDive didn't stay open", "The one you had is still there.")
				return
			end
			tern.kv.set("before", now)
			tern.kv.set("now", id)
			tern.kv.set("window", later:window_key())
			later.layout:close(mine.pane)
		end)
	end)
end

-- Gives MyDive a tab of its own at the end and leaves you where you are.
local function put_away(cx: WindowCx, mine: PaneInfo, here: number)
	local stay: number? = nil
	if here ~= mine.pane then
		stay = here
	else
		for _, pane in ipairs(cx.session:panes()) do
			if pane.tab == mine.tab and pane.pane ~= mine.pane and (stay == nil or pane.pane == beside) then
				stay = pane.pane
			end
		end
	end
	if stay == nil then
		cx:toast("info", "MyDive is already in its own tab")
		return
	end
	cx.layout:focus(stay)
	local tab, why = cx.layout:move_to_new_tab(mine.pane, nil, { focus = false })
	if tab ~= nil then
		cx.layout:name_tab(tab, "MyDive")
	else
		cx:toast("error", "MyDive couldn't move to its own tab", why)
	end
end

type Question = { title: string, yes: string, detail: string, no: string }

local function ask(cx: WindowCx, q: Question, go: (cx: WindowCx) -> ())
	local items: { PickItem } = { { label = q.yes, detail = q.detail, yes = true }, { label = q.no } }
	cx:pick({ placeholder = q.title, icon = "sparkle", action = "choose", items = items })
		:next(function(choice, _err, fresh)
			if choice ~= nil and choice.yes and fresh ~= nil then
				go(fresh)
			end
		end)
end

tern.command({
	id = "show",
	title = "MyDive: Show or put away",
	icon = "sparkle",
	run = function(cx)
		if not free(cx) then
			return
		end
		hold(1000)
		local here = cx.session:focused()
		local now = kept("now")
		find(now, cx, function(mine, fresh)
			local there: PaneInfo? = nil
			if here ~= nil then
				there = fresh.session:pane(here)
			end
			if mine == nil then
				if now ~= nil and kept("window") ~= fresh:window_key() then
					local hint = "Use it there, or click New to start one here."
					fresh:toast("info", "MyDive was last opened in another Tern window", hint)
				else
					open(fresh, here, now or new_id())
				end
			elseif there == nil then
				fresh.layout:focus(mine.pane)
			elseif there.tab == mine.tab then
				put_away(fresh, mine, there.pane)
			elseif fresh.layout:move(mine.pane, there.pane, "right", { focus = true }) then
				beside = there.pane
			else
				fresh:toast("error", "MyDive couldn't move beside this pane", "It's still where it was.")
			end
		end)
	end,
})

tern.command({
	id = "new",
	title = "MyDive: New conversation",
	icon = "plus",
	run = function(cx)
		if not free(cx) then
			return
		end
		local here = cx.session:focused()
		find(kept("now"), cx, function(mine, fresh)
			if mine == nil then
				open(fresh, here, new_id())
				return
			end
			ask(fresh, {
				title = "Start MyDive fresh?",
				yes = "Start fresh",
				detail = "Words you haven't sent it are lost. Drafts and answers are kept.",
				no = "Keep this conversation",
			}, function(later)
				replace(later, here, new_id())
			end)
		end)
	end,
})

tern.command({
	id = "back",
	title = "MyDive: Go back",
	icon = "undo",
	available = function(_cx)
		return kept("before") ~= nil
	end,
	run = function(cx)
		local before = kept("before")
		if before == nil or not free(cx) then
			return
		end
		local here = cx.session:focused()
		find(kept("now"), cx, function(mine, fresh)
			if mine == nil then
				open(fresh, here, before)
				return
			end
			ask(fresh, {
				title = "Go back to the earlier conversation?",
				yes = "Go back",
				detail = "This one closes, and words you haven't sent it are lost.",
				no = "Stay here",
			}, function(later)
				replace(later, here, before)
			end)
		end)
	end,
})

tern.chrome.status(function(_pane: StatusPaneInfo): { StatusSegment }?
	return {
		{ text = "MyDive", icon = "sparkle", tone = "accent", command = "plugin.mydive.show" },
		{ text = "New", icon = "plus", tone = "muted", command = "plugin.mydive.new" },
	}
end)
