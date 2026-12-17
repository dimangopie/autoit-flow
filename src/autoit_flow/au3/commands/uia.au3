; uia.* commands: read-only UI Automation queries (no UIA actions).

#include-once

Global Const $sCLSID_CUIAutomation = "{FF48DBA4-60EF-4201-AA87-54103EEF594E}"
Global Const $sIID_IUIAutomation = "{30CBE57D-D9D0-452A-AB13-7AC5AC4825EE}"
Global Const $sIID_IUIAutomationElement = "{D22108AA-8AC5-49A5-837B-37BBB3D7591E}"
Global Const $sIID_IUIAutomationTreeWalker = "{4042C624-389C-4AFC-A630-9DF854A541FC}"

Global Const $dtagIUIAutomation = "CompareElements hresult(ptr;ptr;long*);" & _
		"CompareRuntimeIds hresult(ptr;ptr;long*);" & _
		"GetRootElement hresult(ptr*);" & _
		"ElementFromHandle hresult(hwnd;ptr*);" & _
		"ElementFromPoint hresult(struct;ptr*);" & _
		"GetFocusedElement hresult(ptr*);" & _
		"GetRootElementBuildCache hresult(ptr;ptr*);" & _
		"ElementFromHandleBuildCache hresult(hwnd;ptr;ptr*);" & _
		"ElementFromPointBuildCache hresult(struct;ptr;ptr*);" & _
		"GetFocusedElementBuildCache hresult(ptr;ptr*);" & _
		"CreateTreeWalker hresult(ptr;ptr*);" & _
		"ControlViewWalker hresult(ptr*);" & _
		"ContentViewWalker hresult(ptr*);" & _
		"RawViewWalker hresult(ptr*);"

Global Const $dtagIUIAutomationElement = "SetFocus hresult();" & _
		"GetRuntimeId hresult(ptr*);" & _
		"FindFirst hresult(long;ptr;ptr*);" & _
		"FindAll hresult(long;ptr;ptr*);" & _
		"FindFirstBuildCache hresult(long;ptr;ptr;ptr*);" & _
		"FindAllBuildCache hresult(long;ptr;ptr;ptr*);" & _
		"BuildUpdatedCache hresult(ptr;ptr*);" & _
		"GetCurrentPropertyValue hresult(int;variant*);" & _
		"GetCurrentPropertyValueEx hresult(int;long;variant*);" & _
		"GetCachedPropertyValue hresult(int;variant*);" & _
		"GetCachedPropertyValueEx hresult(int;long;variant*);" & _
		"GetCurrentPatternAs hresult(int;none;none*);" & _
		"GetCachedPatternAs hresult(int;none;none*);" & _
		"GetCurrentPattern hresult(int;ptr*);" & _
		"GetCachedPattern hresult(int;ptr*);" & _
		"GetCachedParent hresult(ptr*);" & _
		"GetCachedChildren hresult(ptr*);"

Global Const $dtagIUIAutomationTreeWalker = "GetParentElement hresult(ptr;ptr*);" & _
		"GetFirstChildElement hresult(ptr;ptr*);" & _
		"GetLastChildElement hresult(ptr;ptr*);" & _
		"GetNextSiblingElement hresult(ptr;ptr*);" & _
		"GetPreviousSiblingElement hresult(ptr;ptr*);" & _
		"NormalizeElement hresult(ptr;ptr*);" & _
		"GetParentElementBuildCache hresult(ptr;ptr;ptr*);" & _
		"GetFirstChildElementBuildCache hresult(ptr;ptr;ptr*);" & _
		"GetLastChildElementBuildCache hresult(ptr;ptr;ptr*);" & _
		"GetNextSiblingElementBuildCache hresult(ptr;ptr;ptr*);" & _
		"GetPreviousSiblingElementBuildCache hresult(ptr;ptr;ptr*);" & _
		"NormalizeElementBuildCache hresult(ptr;ptr;ptr*);" & _
		"condition hresult(ptr*);"

Global $g_oUia = 0
Global $g_oUiaWalker = 0
Global $g_pUiaWalker = 0
Global $g_tUiaStart = 0
Global $g_iUiaTimeoutMs = 3000
Global $g_iUiaMaxNodes = 500
Global $g_iUiaMaxDepth = 8
Global $g_iUiaCount = 0
Global $g_bUiaTruncated = False
Global $g_bUiaTimedOut = False

Func _UiaTypeName($iType)
	Switch $iType
		Case 50000
			Return "Button"
		Case 50001
			Return "Calendar"
		Case 50002
			Return "CheckBox"
		Case 50003
			Return "ComboBox"
		Case 50004
			Return "Edit"
		Case 50005
			Return "Hyperlink"
		Case 50006
			Return "Image"
		Case 50007
			Return "ListItem"
		Case 50008
			Return "List"
		Case 50009
			Return "Menu"
		Case 50010
			Return "MenuBar"
		Case 50011
			Return "MenuItem"
		Case 50012
			Return "ProgressBar"
		Case 50013
			Return "RadioButton"
		Case 50014
			Return "ScrollBar"
		Case 50015
			Return "Slider"
		Case 50016
			Return "Spinner"
		Case 50017
			Return "StatusBar"
		Case 50018
			Return "Tab"
		Case 50019
			Return "TabItem"
		Case 50020
			Return "Text"
		Case 50021
			Return "ToolBar"
		Case 50022
			Return "ToolTip"
		Case 50023
			Return "Tree"
		Case 50024
			Return "TreeItem"
		Case 50025
			Return "Custom"
		Case 50026
			Return "Group"
		Case 50027
			Return "Thumb"
		Case 50028
			Return "DataGrid"
		Case 50029
			Return "DataItem"
		Case 50030
			Return "Document"
		Case 50031
			Return "SplitButton"
		Case 50032
			Return "Window"
		Case 50033
			Return "Pane"
		Case 50034
			Return "Header"
		Case 50035
			Return "HeaderItem"
		Case 50036
			Return "Table"
		Case 50037
			Return "TitleBar"
		Case 50038
			Return "Separator"
		Case 50039
			Return "SemanticZoom"
		Case 50040
			Return "AppBar"
	EndSwitch
	Return "Unknown"
EndFunc

Func _UiaInit($sView)
	Local $pWalker = 0, $hr = 1
	$g_oUia = ObjCreateInterface($sCLSID_CUIAutomation, $sIID_IUIAutomation, $dtagIUIAutomation)
	If Not IsObj($g_oUia) Then Return False
	Switch $sView
		Case "content"
			$hr = $g_oUia.ContentViewWalker($pWalker)
		Case "raw"
			$hr = $g_oUia.RawViewWalker($pWalker)
		Case Else
			$hr = $g_oUia.ControlViewWalker($pWalker)
	EndSwitch
	If $hr <> 0 Or $pWalker = 0 Then Return False
	$g_pUiaWalker = $pWalker
	$g_oUiaWalker = ObjCreateInterface($pWalker, $sIID_IUIAutomationTreeWalker, $dtagIUIAutomationTreeWalker)
	Return IsObj($g_oUiaWalker)
EndFunc

Func _UiaPropGet($oEl, $iProp, $vDefault = Null)
	Local $v = $vDefault
	Local $hr = $oEl.GetCurrentPropertyValue($iProp, $v)
	If $hr <> 0 Then Return $vDefault
	If IsKeyword($v) Then Return $vDefault
	Return $v
EndFunc

Func _UiaPropStr($oEl, $iProp)
	Local $v = _UiaPropGet($oEl, $iProp, "")
	If IsString($v) Then Return $v
	If IsNumber($v) Then Return String($v)
	Return ""
EndFunc

Func _UiaPropInt($oEl, $iProp, $iDefault = 0)
	Local $v = _UiaPropGet($oEl, $iProp, $iDefault)
	If IsNumber($v) Then Return Int($v)
	If IsString($v) And StringRegExp(StringStripWS($v, 8), '^-?[0-9]+$') Then Return Int(Number($v))
	Return $iDefault
EndFunc

Func _UiaPropBool($oEl, $iProp, $bDefault = False)
	Local $v = _UiaPropGet($oEl, $iProp, $bDefault)
	If IsBool($v) Then Return $v
	If IsNumber($v) Then Return ($v <> 0)
	Return $bDefault
EndFunc

Func _UiaRect($oEl)
	Local $aOut[4] = [0, 0, 0, 0]
	Local $v = _UiaPropGet($oEl, 30001, Null)
	If IsArray($v) And UBound($v) >= 4 Then
		; AutoIt's COM layer returns UIA BoundingRectangle as [x, y, width, height].
		$aOut[0] = Int(_ToNum($v[0], 0))
		$aOut[1] = Int(_ToNum($v[1], 0))
		$aOut[2] = Int(_ToNum($v[2], 0))
		$aOut[3] = Int(_ToNum($v[3], 0))
	EndIf
	Return $aOut
EndFunc

Func _UiaNode($oEl, $iDepth)
	Local $d = _NewDict()
	$d.Item("name") = _UiaPropStr($oEl, 30005)
	Local $iType = _UiaPropInt($oEl, 30003, 0)
	$d.Item("controlTypeId") = $iType
	$d.Item("controlType") = _UiaTypeName($iType)
	$d.Item("localizedControlType") = _UiaPropStr($oEl, 30004)
	$d.Item("automationId") = _UiaPropStr($oEl, 30011)
	$d.Item("className") = _UiaPropStr($oEl, 30012)
	Local $aRect = _UiaRect($oEl)
	$d.Item("x") = $aRect[0]
	$d.Item("y") = $aRect[1]
	$d.Item("width") = $aRect[2]
	$d.Item("height") = $aRect[3]
	$d.Item("enabled") = _UiaPropBool($oEl, 30010, False)
	$d.Item("offscreen") = _UiaPropBool($oEl, 30022, False)
	$d.Item("keyboardFocusable") = _UiaPropBool($oEl, 30009, False)
	$d.Item("hasKeyboardFocus") = _UiaPropBool($oEl, 30008, False)
	$d.Item("processId") = _UiaPropInt($oEl, 30002, 0)
	Local $vValue = _UiaPropGet($oEl, 30045, Null)
	If IsString($vValue) Or IsNumber($vValue) Then
		Local $sValue = String($vValue)
		If $sValue <> "" Then $d.Item("value") = $sValue
	EndIf
	$d.Item("depth") = $iDepth
	Return $d
EndFunc

Func _UiaCollect($oEl, $iDepth)
	If $g_iUiaCount >= $g_iUiaMaxNodes Then
		$g_bUiaTruncated = True
		Return Null
	EndIf
	If TimerDiff($g_tUiaStart) > $g_iUiaTimeoutMs Then
		$g_bUiaTimedOut = True
		$g_bUiaTruncated = True
		Return Null
	EndIf
	$g_iUiaCount += 1
	Local $dNode = _UiaNode($oEl, $iDepth)
	If $iDepth >= $g_iUiaMaxDepth Then Return $dNode
	Local $aKids[0]
	Local $pChild = 0
	Local $hr = $g_oUiaWalker.GetFirstChildElement($oEl, $pChild)
	While $hr = 0 And $pChild <> 0
		If $g_iUiaCount >= $g_iUiaMaxNodes Then
			$g_bUiaTruncated = True
			ExitLoop
		EndIf
		If TimerDiff($g_tUiaStart) > $g_iUiaTimeoutMs Then
			$g_bUiaTimedOut = True
			$g_bUiaTruncated = True
			ExitLoop
		EndIf
		Local $oChild = ObjCreateInterface($pChild, $sIID_IUIAutomationElement, $dtagIUIAutomationElement)
		If IsObj($oChild) Then
			Local $dKid = _UiaCollect($oChild, $iDepth + 1)
			If IsObj($dKid) Then _Push($aKids, $dKid)
		EndIf
		Local $pNext = 0
		$hr = $g_oUiaWalker.GetNextSiblingElement($pChild, $pNext)
		$pChild = $pNext
	WEnd
	If UBound($aKids) > 0 Then $dNode.Item("children") = $aKids
	Return $dNode
EndFunc

Func _CmdUiaQuery($p)
	Local $h = _GetValidWindow($p)
	If $h = 0 Then Return
	Local $sViewIn = _Get($p, "view", "control")
	If Not IsString($sViewIn) Then $sViewIn = "control"
	Local $sView = StringLower(StringStripWS($sViewIn, 8))
	If $sView = "" Then $sView = "control"
	If $sView <> "control" And $sView <> "content" And $sView <> "raw" Then
		_Fail("USAGE_ERROR", "view must be one of: control, content, raw")
		Return
	EndIf
	Local $iDepth = Int(_ToNum(_Get($p, "depth", 8), 8))
	If $iDepth < 0 Then $iDepth = 0
	If $iDepth > 64 Then $iDepth = 64
	Local $iMaxNodes = Int(_ToNum(_Get($p, "maxNodes", 500), 500))
	If $iMaxNodes < 1 Then $iMaxNodes = 1
	If $iMaxNodes > 5000 Then $iMaxNodes = 5000
	Local $iTimeoutMs = Int(_ToNum(_Get($p, "timeoutMs", 3000), 3000))
	If $iTimeoutMs < 100 Then $iTimeoutMs = 100
	If $iTimeoutMs > 30000 Then $iTimeoutMs = 30000

	$g_iUiaMaxDepth = $iDepth
	$g_iUiaMaxNodes = $iMaxNodes
	$g_iUiaTimeoutMs = $iTimeoutMs
	$g_iUiaCount = 0
	$g_bUiaTruncated = False
	$g_bUiaTimedOut = False
	$g_oUia = 0
	$g_oUiaWalker = 0
	$g_pUiaWalker = 0
	If Not _UiaInit($sView) Then
		_Fail("EXECUTOR_ERROR", "UI Automation is not available or walker could not be created")
		Return
	EndIf

	Local $pEl = 0
	Local $hr = $g_oUia.ElementFromHandle($h, $pEl)
	If $hr <> 0 Or $pEl = 0 Then
		_Fail("EXECUTOR_ERROR", "UI Automation could not resolve window hwnd " & Number($h))
		Return
	EndIf
	Local $oRoot = ObjCreateInterface($pEl, $sIID_IUIAutomationElement, $dtagIUIAutomationElement)
	If Not IsObj($oRoot) Then
		_Fail("EXECUTOR_ERROR", "UI Automation element could not be created")
		Return
	EndIf
	$g_tUiaStart = TimerInit()
	Local $dRoot = _UiaCollect($oRoot, 0)
	If Not IsObj($dRoot) Then
		If $g_bUiaTimedOut Then
			_Fail("EXECUTOR_ERROR", "UI Automation query timed out before reading the root element")
		Else
			_Fail("EXECUTOR_ERROR", "UI Automation query failed before reading the root element")
		EndIf
		Return
	EndIf

	Local $dRes = _NewDict()
	$dRes.Item("hwnd") = Number($h)
	$dRes.Item("view") = $sView
	$dRes.Item("root") = $dRoot
	$dRes.Item("nodeCount") = $g_iUiaCount
	$dRes.Item("truncated") = $g_bUiaTruncated
	$dRes.Item("timedOut") = $g_bUiaTimedOut
	$dRes.Item("maxDepth") = $iDepth
	$dRes.Item("maxNodes") = $iMaxNodes
	$dRes.Item("elapsedMs") = Int(TimerDiff($g_tUiaStart))
	_Ok($dRes)
EndFunc
