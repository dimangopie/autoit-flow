; AutoIt executor entry point.
; Usage: AutoIt3.exe dispatch.au3 <request.json> <response.json>
; Reads a UTF-8 JSON request, dispatches the command and writes a UTF-8 JSON
; response. stdout is kept empty; diagnostics go to stderr.

#include-once
#include <ScreenCapture.au3>
#include <Misc.au3>
#include <WinAPISysWin.au3>
#include <WinAPISysInternals.au3>
#include <WinAPIGdi.au3>
#include <WinAPIProc.au3>
#include <WinAPISys.au3>
#include <Security.au3>

#include "lib/json.au3"
#include "lib/util.au3"
#include "commands/system.au3"
#include "commands/window.au3"
#include "commands/screen.au3"
#include "commands/process.au3"
#include "commands/input.au3"
#include "commands/control.au3"
#include "commands/uia.au3"

; Make this process per-monitor DPI aware so every coordinate and rectangle is
; in physical screen pixels.
If Not DllCall("user32.dll", "bool", "SetProcessDpiAwarenessContext", "ptr", -4)[0] Then
	; Older Windows versions do not provide the per-monitor context API.
	DllCall("user32.dll", "bool", "SetProcessDPIAware")
EndIf

Func _ReadRequest($sPath)
	Local $s = _ReadUtf8($sPath)
	If @error Then Return SetError(1, 0, Null)
	Local $v = _JsonParse($s)
	If @error Then Return SetError(2, 0, Null)
	Return $v
EndFunc

Func _WriteErrorResponse($sCode, $sMessage)
	$g_bOk = False
	$g_sErrCode = $sCode
	$g_sErrMsg = $sMessage
	_WriteResponse()
EndFunc

Func _WriteResponse()
	Local $d = _NewDict()
	If $g_bOk Then
		$d.Item("ok") = True
		Local $v = $g_vData
		If IsKeyword($v) Then $v = _NewDict()
		$d.Item("data") = $v
	Else
		$d.Item("ok") = False
		Local $dErr = _NewDict()
		$dErr.Item("code") = $g_sErrCode
		$dErr.Item("message") = $g_sErrMsg
		$d.Item("error") = $dErr
	EndIf
	Local $sJson = _JsonEncode($d)
	If @error Then
		Local $sFallback = '{"ok":false,"error":{"code":"EXECUTOR_ERROR","message":"failed to encode response"}}'
		_WriteUtf8($g_sRespFile, $sFallback)
		Return
	EndIf
	_WriteUtf8($g_sRespFile, $sJson)
EndFunc

If $CmdLine[0] < 2 Then
	ConsoleWriteError("usage: AutoIt3.exe dispatch.au3 <request.json> <response.json>" & @CRLF)
	Exit(2)
EndIf
$g_sReqFile = $CmdLine[1]
$g_sRespFile = $CmdLine[2]

Local $vReq = _ReadRequest($g_sReqFile)
If @error Then
	ConsoleWriteError("failed to read/parse request: " & $g_sReqFile & " (error " & @error & ")" & @CRLF)
	_WriteErrorResponse("USAGE_ERROR", "failed to read or parse request JSON")
	Exit(0)
EndIf
If Not IsObj($vReq) Then
	_WriteErrorResponse("USAGE_ERROR", "request must be a JSON object")
	Exit(0)
EndIf

Local $sCommand = ""
If IsString(_Get($vReq, "command", "")) Then $sCommand = _Get($vReq, "command", "")
Local $vParams = _Get($vReq, "params", Null)
If Not IsObj($vParams) Then
	Local $dEmpty = _NewDict()
	$vParams = $dEmpty
EndIf

$g_bOk = False
$g_sErrCode = "EXECUTOR_ERROR"
$g_sErrMsg = ""
$g_vData = Null

Switch $sCommand
	Case "ping"
		_CmdPing($vParams)
	Case "window.list"
		_CmdWindowList($vParams)
	Case "window.info"
		_CmdWindowInfo($vParams)
	Case "window.activate"
		_CmdWindowActivate($vParams)
	Case "window.close"
		_CmdWindowClose($vParams)
	Case "window.show"
		_CmdWindowShow($vParams)
	Case "window.move"
		_CmdWindowMove($vParams)
	Case "window.tree"
		_CmdWindowTree($vParams)
	Case "uia.query"
		_CmdUiaQuery($vParams)
	Case "screen.capture"
		_CmdScreenCapture($vParams)
	Case "screen.info"
		_CmdScreenInfo($vParams)
	Case "cursor.position"
		_CmdCursorPosition($vParams)
	Case "process.list"
		_CmdProcessList($vParams)
	Case "process.start"
		_CmdProcessStart($vParams)
	Case "process.kill"
		_CmdProcessKill($vParams)
	Case "input.click"
		_CmdInputClick($vParams)
	Case "input.scroll"
		_CmdInputScroll($vParams)
	Case "input.move"
		_CmdInputMove($vParams)
	Case "input.drag"
		_CmdInputDrag($vParams)
	Case "input.stroke"
		_CmdInputStroke($vParams)
	Case "input.key"
		_CmdInputKey($vParams)
	Case "input.type"
		_CmdInputType($vParams)
	Case "clipboard.get"
		_CmdClipboardGet($vParams)
	Case "clipboard.set"
		_CmdClipboardSet($vParams)
	Case "control.click"
		_CmdControlClick($vParams)
	Case "control.settext"
		_CmdControlSetText($vParams)
	Case Else
		_Fail("USAGE_ERROR", "unknown command: " & $sCommand)
EndSwitch

If $g_bOk = False And ($g_sErrCode = "" Or $g_sErrMsg = "") Then
	$g_sErrCode = "EXECUTOR_ERROR"
	$g_sErrMsg = "command did not produce a result"
EndIf

_WriteResponse()
If @error Then
	ConsoleWriteError("failed to write response: " & $g_sRespFile & @CRLF)
	Exit(1)
EndIf
Exit(0)
