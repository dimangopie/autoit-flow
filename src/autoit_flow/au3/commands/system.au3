; ping and clipboard.* commands.

#include-once

Func _CmdPing($p)
	Local $d = _NewDict()
	$d.Item("pong") = True
	$d.Item("version") = "1.0.0"
	_Ok($d)
EndFunc

Func _CmdClipboardGet($p)
	Local $s = ClipGet()
	If @error Then $s = ""
	Local $d = _NewDict()
	$d.Item("text") = $s
	_Ok($d)
EndFunc

Func _CmdClipboardSet($p)
	Local $vText = _Get($p, "text", Null)
	If IsKeyword($vText) Or Not IsString($vText) Then
		_Fail("USAGE_ERROR", "text (string) is required")
		Return
	EndIf
	ClipPut($vText)
	If @error Then
		_Fail("EXECUTOR_ERROR", "failed to set clipboard")
		Return
	EndIf
	Local $d = _NewDict()
	$d.Item("ok") = True
	_Ok($d)
EndFunc
