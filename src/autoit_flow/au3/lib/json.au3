; Minimal, self-contained JSON parser/encoder for AutoIt Flow executor.
;
; Mapping:
;   JSON object -> Scripting.Dictionary (case-sensitive keys)
;   JSON array  -> AutoIt 1-based array
;   JSON string -> AutoIt string (UTF-16 internally)
;   JSON number -> AutoIt number
;   JSON bool   -> AutoIt boolean
;   JSON null   -> AutoIt Null keyword
;
; Source files are ASCII only. Non-ASCII characters arrive either as
; literal UTF-16 read from a UTF-8 request file, or as \uXXXX escapes
; (the Node client always escapes non-ASCII, see asciiJson()).
; Encoded output escapes every character outside printable ASCII, so the
; response file is pure ASCII and therefore valid UTF-8.

#include-once

Global $g_bJsonErr = False
Global $g_sJson = ""
Global $g_iJsonPos = 1
Global $g_iJsonLen = 0

Func _JsonParse($sText)
	$g_sJson = $sText
	$g_iJsonPos = 1
	$g_iJsonLen = StringLen($sText)
	$g_bJsonErr = False
	If $g_iJsonLen = 0 Then Return SetError(1, 0, 0)
	; Strip UTF-8 BOM if present (AutoIt UTF-8 read turns it into U+FEFF).
	If StringLeft($g_sJson, 1) = ChrW(0xFEFF) Then
		$g_sJson = StringMid($g_sJson, 2)
		$g_iJsonLen = StringLen($g_sJson)
		$g_iJsonPos = 1
	EndIf
	Local $vValue = _JsonParseValue()
	If $g_bJsonErr Then Return SetError(1, 0, 0)
	_JsonSkipWs()
	If $g_iJsonPos <= $g_iJsonLen Then Return SetError(2, 0, 0)
	Return $vValue
EndFunc

Func _JsonSkipWs()
	Local $sCh
	While $g_iJsonPos <= $g_iJsonLen
		$sCh = StringMid($g_sJson, $g_iJsonPos, 1)
		If $sCh = " " Or $sCh = @TAB Or $sCh = @CR Or $sCh = @LF Then
			$g_iJsonPos += 1
		Else
			ExitLoop
		EndIf
	WEnd
EndFunc

Func _JsonParseValue()
	_JsonSkipWs()
	If $g_iJsonPos > $g_iJsonLen Then
		$g_bJsonErr = True
		Return 0
	EndIf
	Local $sCh = StringMid($g_sJson, $g_iJsonPos, 1)
	If $sCh = "{" Then Return _JsonParseObject()
	If $sCh = "[" Then Return _JsonParseArray()
	If $sCh = '"' Then
		$g_iJsonPos += 1
		Return _JsonParseString()
	EndIf
	If $sCh = "t" Then
		If StringMid($g_sJson, $g_iJsonPos, 4) = "true" Then
			$g_iJsonPos += 4
			Return True
		EndIf
		$g_bJsonErr = True
		Return 0
	EndIf
	If $sCh = "f" Then
		If StringMid($g_sJson, $g_iJsonPos, 5) = "false" Then
			$g_iJsonPos += 5
			Return False
		EndIf
		$g_bJsonErr = True
		Return 0
	EndIf
	If $sCh = "n" Then
		If StringMid($g_sJson, $g_iJsonPos, 4) = "null" Then
			$g_iJsonPos += 4
			Return Null
		EndIf
		$g_bJsonErr = True
		Return 0
	EndIf
	; number
	Local $iStart = $g_iJsonPos
	While $g_iJsonPos <= $g_iJsonLen
		Local $sN = StringMid($g_sJson, $g_iJsonPos, 1)
		If StringInStr("0123456789+-.eE", $sN) > 0 Then
			$g_iJsonPos += 1
		Else
			ExitLoop
		EndIf
	WEnd
	Local $sTok = StringMid($g_sJson, $iStart, $g_iJsonPos - $iStart)
	If Not StringRegExp($sTok, '^-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?$') Then
		$g_bJsonErr = True
		Return 0
	EndIf
	Return Number($sTok)
EndFunc

Func _JsonParseString()
	Local $sOut = "", $iQ, $iB, $iNext, $sE, $sHex
	While Not $g_bJsonErr
		$iQ = StringInStr($g_sJson, '"', 0, 1, $g_iJsonPos)
		$iB = StringInStr($g_sJson, "\", 0, 1, $g_iJsonPos)
		If $iQ = 0 And $iB = 0 Then
			$g_bJsonErr = True
			ExitLoop
		EndIf
		If $iQ > 0 And ($iB = 0 Or $iQ < $iB) Then
			$iNext = $iQ
		Else
			$iNext = $iB
		EndIf
		If $iNext > $g_iJsonPos Then
			$sOut &= StringMid($g_sJson, $g_iJsonPos, $iNext - $g_iJsonPos)
		EndIf
		$g_iJsonPos = $iNext
		If $iNext = $iQ Then
			$g_iJsonPos += 1
			Return $sOut
		EndIf
		; backslash escape
		$g_iJsonPos += 1
		$sE = StringMid($g_sJson, $g_iJsonPos, 1)
		$g_iJsonPos += 1
		Switch $sE
			Case '"'
				$sOut &= '"'
			Case '\'
				$sOut &= '\'
			Case '/'
				$sOut &= '/'
			Case 'b'
				$sOut &= Chr(8)
			Case 'f'
				$sOut &= Chr(12)
			Case 'n'
				$sOut &= Chr(10)
			Case 'r'
				$sOut &= Chr(13)
			Case 't'
				$sOut &= Chr(9)
			Case 'u'
				$sHex = StringMid($g_sJson, $g_iJsonPos, 4)
				If StringLen($sHex) < 4 Or Not StringRegExp($sHex, '^[0-9A-Fa-f]{4}$') Then
					$g_bJsonErr = True
					ExitLoop
				EndIf
				$g_iJsonPos += 4
				$sOut &= ChrW(Dec($sHex))
			Case Else
				$g_bJsonErr = True
				ExitLoop
		EndSwitch
	WEnd
	Return ""
EndFunc

Func _JsonParseObject()
	Local $dObj = ObjCreate("Scripting.Dictionary")
	$dObj.CompareMode = 0
	Local $sCh
	$g_iJsonPos += 1
	_JsonSkipWs()
	If StringMid($g_sJson, $g_iJsonPos, 1) = "}" Then
		$g_iJsonPos += 1
		Return $dObj
	EndIf
	While Not $g_bJsonErr
		_JsonSkipWs()
		If StringMid($g_sJson, $g_iJsonPos, 1) <> '"' Then
			$g_bJsonErr = True
			ExitLoop
		EndIf
		$g_iJsonPos += 1
		Local $sKey = _JsonParseString()
		If $g_bJsonErr Then ExitLoop
		_JsonSkipWs()
		If StringMid($g_sJson, $g_iJsonPos, 1) <> ":" Then
			$g_bJsonErr = True
			ExitLoop
		EndIf
		$g_iJsonPos += 1
		Local $vVal = _JsonParseValue()
		If $g_bJsonErr Then ExitLoop
		$dObj.Item($sKey) = $vVal
		_JsonSkipWs()
		$sCh = StringMid($g_sJson, $g_iJsonPos, 1)
		If $sCh = "," Then
			$g_iJsonPos += 1
			ContinueLoop
		EndIf
		If $sCh = "}" Then
			$g_iJsonPos += 1
			ExitLoop
		EndIf
		$g_bJsonErr = True
		ExitLoop
	WEnd
	Return $dObj
EndFunc

Func _JsonParseArray()
	Local $aArr[0]
	Local $iCount = 0
	Local $sCh
	$g_iJsonPos += 1
	_JsonSkipWs()
	If StringMid($g_sJson, $g_iJsonPos, 1) = "]" Then
		$g_iJsonPos += 1
		Return $aArr
	EndIf
	While Not $g_bJsonErr
		Local $vVal = _JsonParseValue()
		If $g_bJsonErr Then ExitLoop
		If $iCount >= UBound($aArr) Then ReDim $aArr[$iCount + 1]
		$aArr[$iCount] = $vVal
		$iCount += 1
		_JsonSkipWs()
		$sCh = StringMid($g_sJson, $g_iJsonPos, 1)
		If $sCh = "," Then
			$g_iJsonPos += 1
			ContinueLoop
		EndIf
		If $sCh = "]" Then
			$g_iJsonPos += 1
			ExitLoop
		EndIf
		$g_bJsonErr = True
		ExitLoop
	WEnd
	If $g_bJsonErr Then Return $aArr
	If UBound($aArr) > $iCount Then ReDim $aArr[$iCount]
	Return $aArr
EndFunc

Func _JsonEncode($vValue)
	If IsString($vValue) Then Return _JsonEncodeString($vValue)
	If IsBool($vValue) Then
		If $vValue Then Return "true"
		Return "false"
	EndIf
	If IsNumber($vValue) Then Return _JsonNumber($vValue)
	If IsArray($vValue) Then
		Local $sArr = "[", $iN = UBound($vValue)
		For $i = 0 To $iN - 1
			If $i > 0 Then $sArr &= ","
			$sArr &= _JsonEncode($vValue[$i])
		Next
		Return $sArr & "]"
	EndIf
	If IsObj($vValue) Then
		If ObjName($vValue) = "Scripting.Dictionary" Or ObjName($vValue) = "Dictionary" Then
			Local $sObj = "{", $aKeys = $vValue.Keys(), $bFirst = True
			For $i = 0 To UBound($aKeys) - 1
				If Not $bFirst Then $sObj &= ","
				$bFirst = False
				$sObj &= _JsonEncodeString($aKeys[$i]) & ":" & _JsonEncode($vValue.Item($aKeys[$i]))
			Next
			Return $sObj & "}"
		EndIf
	EndIf
	; Null keyword (IsKeyword) and anything unknown encode as null.
	Return "null"
EndFunc

Func _JsonEncodeString($sStr)
	Local $sOut = '"', $iLen = StringLen($sStr), $iCh, $iCode, $iHi, $iLo
	For $i = 1 To $iLen
		$iCh = StringMid($sStr, $i, 1)
		$iCode = AscW($iCh)
		If $iCode < 0 Then $iCode += 65536
		If $iCode > 0xFFFF Then
			; Single UTF-16 unit holding a supplementary code point.
			$iHi = 0xD800 + BitShift($iCode - 0x10000, 10)
			$iLo = 0xDC00 + BitAnd($iCode - 0x10000, 0x3FF)
			$sOut &= "\u" & Hex($iHi, 4) & "\u" & Hex($iLo, 4)
		ElseIf $iCode = 34 Then
			$sOut &= '\"'
		ElseIf $iCode = 92 Then
			$sOut &= '\\'
		ElseIf $iCode = 8 Then
			$sOut &= '\b'
		ElseIf $iCode = 12 Then
			$sOut &= '\f'
		ElseIf $iCode = 10 Then
			$sOut &= '\n'
		ElseIf $iCode = 13 Then
			$sOut &= '\r'
		ElseIf $iCode = 9 Then
			$sOut &= '\t'
		ElseIf $iCode < 32 Or $iCode > 126 Then
			$sOut &= "\u" & Hex($iCode, 4)
		Else
			$sOut &= $iCh
		EndIf
	Next
	Return $sOut & '"'
EndFunc

Func _JsonNumber($nNum)
	If $nNum <> $nNum Then Return "null"
	If Abs($nNum) <= 9007199254740992 Then
		If $nNum = Int($nNum) Then Return StringFormat("%.0f", $nNum)
	EndIf
	Return StringFormat("%.17g", $nNum)
EndFunc
