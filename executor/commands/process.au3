; process.* commands.

#include-once

Func _CmdProcessList($p)
	Local $vFilter = _Get($p, "name", "")
	Local $sNeedle = ""
	If IsString($vFilter) Then $sNeedle = StringStripWS($vFilter, 8)
	Local $aList = ProcessList()
	Local $aOut[0]
	For $i = 1 To $aList[0][0]
		Local $sName = $aList[$i][0]
		Local $iPid = $aList[$i][1]
		If $iPid = @AutoItPID Then ContinueLoop
		If $sNeedle <> "" And Not _ProcNameMatches($sName, $sNeedle) Then ContinueLoop
		Local $d = _NewDict()
		$d.Item("pid") = $iPid
		$d.Item("name") = $sName
		Local $sPath = _ProcFullPath($iPid)
		If $sPath <> "" Then $d.Item("path") = $sPath
		_Push($aOut, $d)
	Next
	Local $dRes = _NewDict()
	$dRes.Item("processes") = $aOut
	_Ok($dRes)
EndFunc

Func _CmdProcessStart($p)
	Local $sPath = _Get($p, "path", "")
	If Not IsString($sPath) Or StringStripWS($sPath, 8) = "" Then
		_Fail("USAGE_ERROR", "path is required")
		Return
	EndIf
	Local $vArgs = _Get($p, "args", "")
	Local $sArgs = ""
	If IsArray($vArgs) Then
		For $i = 0 To UBound($vArgs) - 1
			Local $sArg = String($vArgs[$i])
			If $sArg = "" Or StringRegExp($sArg, '\s') Then
				$sArg = '"' & StringReplace($sArg, '"', '\"') & '"'
			EndIf
			If $i > 0 Then $sArgs &= " "
			$sArgs &= $sArg
		Next
	ElseIf IsString($vArgs) Then
		$sArgs = $vArgs
	EndIf
	Local $sCwd = _Get($p, "cwd", "")
	If Not IsString($sCwd) Then $sCwd = ""
	Local $bShell = _ToBool(_Get($p, "shell", False), False)
	Local $bUri = StringRegExp($sPath, '^[A-Za-z][A-Za-z0-9+.\-]*://') = 1
	Local $iPid = 0
	If $bShell Or $bUri Then
		Local $aCall = DllCall("shell32.dll", "int", "ShellExecuteW", "hwnd", 0, "wstr", "open", "wstr", $sPath, "wstr", $sArgs, "wstr", $sCwd, "int", 1)
		If @error Or $aCall[0] <= 32 Then
			Local $iCode = 0
			If Not @error Then $iCode = $aCall[0]
			_Fail("EXECUTOR_ERROR", "ShellExecute failed for '" & $sPath & "' (code " & $iCode & ")")
			Return
		EndIf
		$iPid = 0
	Else
		Local $sCmd = '"' & $sPath & '"'
		If $sArgs <> "" Then $sCmd &= " " & $sArgs
		$iPid = Run($sCmd, $sCwd, 1)
		If @error Or $iPid = 0 Then
			; Non-executable document or shell association: fall back to ShellExecute.
			If FileExists($sPath) Then
				Local $aCall = DllCall("shell32.dll", "int", "ShellExecuteW", "hwnd", 0, "wstr", "open", "wstr", $sPath, "wstr", $sArgs, "wstr", $sCwd, "int", 1)
				If Not @error And $aCall[0] > 32 Then
					$iPid = 0
				Else
					_Fail("EXECUTOR_ERROR", "failed to start process: " & $sPath)
					Return
				EndIf
			Else
				_Fail("EXECUTOR_ERROR", "failed to start process: " & $sPath)
				Return
			EndIf
		EndIf
	EndIf
	Local $d = _NewDict()
	$d.Item("pid") = $iPid
	_Ok($d)
EndFunc

Func _CmdProcessKill($p)
	Local $bHasPid = _Has($p, "pid")
	Local $iPid = 0
	If $bHasPid Then $iPid = Int(_ToNum(_Get($p, "pid", 0), 0))
	Local $vName = _Get($p, "name", "")
	Local $sName = ""
	If IsString($vName) Then $sName = StringStripWS($vName, 8)
	If Not $bHasPid And $sName = "" Then
		_Fail("USAGE_ERROR", "pid or name is required")
		Return
	EndIf
	If $bHasPid And $iPid > 0 Then
		If Not ProcessExists($iPid) Then
			_Fail("TARGET_NOT_FOUND", "process not found: pid " & $iPid)
			Return
		EndIf
		If $iPid = @AutoItPID Then
			_Fail("USAGE_ERROR", "refusing to kill the executor process itself")
			Return
		EndIf
		Local $bKilled = ProcessClose($iPid)
		If @error Or $bKilled = 0 Then
			_Fail("EXECUTOR_ERROR", "failed to kill process: pid " & $iPid)
			Return
		EndIf
		Local $d = _NewDict()
		$d.Item("killed") = 1
		_Ok($d)
		Return
	EndIf
	If $sName = "" Then
		_Fail("USAGE_ERROR", "pid or name is required")
		Return
	EndIf
	Local $aList = ProcessList()
	Local $iKilled = 0
	For $i = 1 To $aList[0][0]
		If $aList[$i][1] = @AutoItPID Then ContinueLoop
		If _ProcNameMatches($aList[$i][0], $sName) Then
			If ProcessClose($aList[$i][1]) Then $iKilled += 1
		EndIf
	Next
	If $iKilled = 0 Then
		_Fail("TARGET_NOT_FOUND", "no process matched name: " & $sName)
		Return
	EndIf
	Local $dRes = _NewDict()
	$dRes.Item("killed") = $iKilled
	_Ok($dRes)
EndFunc
