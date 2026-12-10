-- LangGraph Swagger.app: a stay-open applet, so the Dock icon and Quit work.
-- All the real work is in bootstrap.sh next to this script (Contents/Resources).
property boot : ""
property seenAlive : false
property launchedAt : missing value

on run
	set boot to quoted form of POSIX path of (path to resource "bootstrap.sh")
	set launchedAt to current date
	-- background it: first launch installs uv and the package, which takes a minute
	do shell script boot & " start > /dev/null 2>&1 &"
end run

on reopen
	-- Dock click or second launch: show a window on the running server
	do shell script boot & " start > /dev/null 2>&1 &"
end reopen

on idle
	-- quit with the server (the UI's 종료 button), once it has started at least once
	try
		do shell script boot & " alive"
		set seenAlive to true
	on error
		if seenAlive or ((current date) - launchedAt) > 120 then quit
	end try
	return 3
end idle

on quit
	try
		do shell script boot & " stop"
	end try
	continue quit
end quit
