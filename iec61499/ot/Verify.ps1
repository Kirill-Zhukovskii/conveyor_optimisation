param(
    [string]$StudioBin = 'C:\Program Files\Schneider Electric\EcoStruxure Automation Expert - Buildtime 25.0\Studio\bin',
    [string]$Project = (Join-Path $PSScriptRoot '..\..\EAE_solution')
)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path $Project).Path
$iec = Join-Path $root IEC61499
$hmi = Join-Path $root HMI\resource_agent
$framework = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319'
$out = Join-Path ([IO.Path]::GetTempPath()) ('AgentCheck-' + [Guid]::NewGuid().ToString())
[IO.Directory]::CreateDirectory($out) | Out-Null
$refs = @("/reference:$StudioBin\NxtControl.GuiFramework.dll", "/reference:$StudioBin\NxtControl.ComponentModel.dll",
          "/reference:$framework\netstandard.dll", '/reference:System.Windows.Forms.dll', '/reference:System.Drawing.dll')
$symbols = Join-Path $StudioBin '..\data\hmiLibrary\HMIBaseSymbols\bin\Windows\Release\HMIBaseSymbols.dll'
$appBase = Join-Path $env:ProgramData 'Schneider Electric\Libraries\SE.App2Base-25.0.0.10\HMI\SE.App2Base.HMI.dll'
$refs += "/reference:$symbols", "/reference:$appBase"
Copy-Item -LiteralPath $symbols,$appBase -Destination $out
$sources = (Get-ChildItem -LiteralPath $hmi -Filter *.cs).FullName
# Replay the ECC straight from the FBT. Only the small ST subset in this block
# is translated. This checks event sequencing independently of the EAE runtime.

[xml]$adapterDoc = Get-Content -Raw -LiteralPath "$iec\NegotiationPeer.adp"

$src = New-Object Text.StringBuilder
function Add-TraceLine([string]$line) { [void]$src.AppendLine($line) }
function Add-TraceFields($fields) {
    foreach ($field in $fields) {
        $type = @{BOOL='bool';DINT='int';LREAL='double';STRING='string'}[$field.Type.Split('[')[0]]
        if (!$type) { throw "Unrecognized type $($field.Type)" }
        if ($field.ArraySize) {
            Add-TraceLine "public $type[] $($field.Name) = new $type[$($field.ArraySize)];"
        } else {
            $init = if ($type -eq 'string') {' = ""'} else {''}
            Add-TraceLine "public $type $($field.Name)$init;"
        }
    }
}
Add-TraceLine 'class PeerPort {'
Add-TraceFields $adapterDoc.SelectNodes('//VarDeclaration')
Add-TraceLine '} partial class EccTrace {'
foreach ($part in 'anomally_detection','BacklogDispatch','OTMessageBus') {
[xml]$eccDoc = Get-Content -Raw -LiteralPath "$iec\$part.fbt"
$basic = $eccDoc.FBType.BasicFB
if ($part -eq 'BacklogDispatch') { Add-TraceLine '} partial class BacklogTrace {' }
if ($part -eq 'OTMessageBus') {
    Add-TraceLine '} partial class BusTrace {'
    foreach ($socket in $eccDoc.FBType.InterfaceList.Sockets.AdapterDeclaration) {
        Add-TraceLine "readonly PeerPort $($socket.Name) = new PeerPort();"
    }
}
Add-TraceFields $eccDoc.SelectNodes('//VarDeclaration')
foreach ($algorithm in $basic.Algorithm) {
    $body = $algorithm.ST.InnerText -replace '(?s)\(\*.*?\*\)', ''
    $body = $body -creplace '\bELSIF\b','} else if (' -creplace '\bIF\b','if (' -creplace '\bTHEN\b',') {' -creplace '\bELSE\b','} else {' -creplace 'END_IF;', '}'
    $body = $body -creplace '\bAND\b','&&' -creplace '\bOR\b','||' -creplace '\bNOT\b','!' -creplace '\bMOD\b','%'
    $body = $body -creplace '\bTRUE\b','true' -creplace '\bFALSE\b','false' -replace "'",'"'
    $body = $body -replace '(?<![:<>])=','==' -replace '<>', '!=' -replace ':=','='
    Add-TraceLine "void Run$($algorithm.Name)() { $body }"
}
$first = $basic.ECC.ECState[0].Name
Add-TraceLine "string ${part}State = ""$first"";"
Add-TraceLine "void ${part}Step(string input) { for (int i=0; i<40; ++i) { string next=null; switch (${part}State) {"
foreach ($state in $basic.ECC.ECState) {
    Add-TraceLine "case ""$($state.Name)"":"
    foreach ($edge in $basic.ECC.ECTransition | Where-Object Source -eq $state.Name) {
        $cond = $edge.Condition
        if ($cond -eq '1') { $cond = 'input == null' }
        elseif ($cond -cmatch '^([A-Z0-9_]+)\[(\w+)\]$') { $cond = "input == ""$($Matches[1])"" && $($Matches[2])" }
        elseif ($cond -cmatch '^([A-Z0-9_]+|(Station[1-5]|Communication)\.[A-Z_]+)$') { $cond = "input == ""$cond""" }
        Add-TraceLine "if ($cond) { if(next!=null) throw new System.Exception(""ambiguous transitions in ""+${part}State); next=""$($edge.Destination)""; }"
    }
    Add-TraceLine 'break;'
}
Add-TraceLine "} if(next==null) return; ${part}State=next; input=null; switch(${part}State) {"
foreach ($state in $basic.ECC.ECState) {
    Add-TraceLine "case ""$($state.Name)"":"
    foreach ($action in $state.SelectNodes('./ECAction')) {
        if ($action.Algorithm) {Add-TraceLine "Run$($action.Algorithm)();"}
        if ($action.Output) {Add-TraceLine "Emit(""$($action.Output)"");"}
    }
    Add-TraceLine 'break;'
}
Add-TraceLine '} } throw new System.Exception("ECC loop"); }'
}
Add-TraceLine '}'
[IO.File]::WriteAllText("$out\EccTrace.g.cs",$src.ToString())
$sources += "$out\EccTrace.g.cs","$PSScriptRoot\EccChecks.cs","$PSScriptRoot\NetworkChecks.cs"
& "$framework\csc.exe" /nologo /target:exe "/out:$out\AgentChecks.exe" $refs $sources "$PSScriptRoot\AgentChecks.cs"
if ($LASTEXITCODE) {throw 'HMI source compile failed'}
# Reflection on the symbol's confirmation method loads the EAE base class.
Copy-Item -LiteralPath "$StudioBin\NxtControl.GuiFramework.dll","$StudioBin\NxtControl.ComponentModel.dll" -Destination $out
& "$out\AgentChecks.exe"
if ($LASTEXITCODE) {throw 'C# assertions failed'}

# Validate WITH associations, event binding order, data types and both networks.
function Assert-AgentCondition($ok, $description) {
    if (!$ok) {throw "Invalid agent project: $description"}
}
$types = @{}
Get-ChildItem -Path $iec -Include '*.fbt','*.adp' -File -Recurse | ForEach-Object {
    [xml]$doc = Get-Content -LiteralPath $_.FullName -Raw
    $fb = $doc.DocumentElement
    $ports = @{}
    foreach ($port in $fb.InterfaceList.SelectNodes('./*/*')) {
        $ports[$port.ID] = $port
    }
    foreach ($event in $fb.InterfaceList.SelectNodes('./*/Event')) {
        $side = if ($event.ParentNode.LocalName -eq 'EventInputs') {'InputVars'} else {'OutputVars'}
        foreach ($w in $event.SelectNodes('./With')) {
            Assert-AgentCondition ($w.Var -in $fb.InterfaceList.$side.VarDeclaration.Name) "$($fb.Name).$($event.Name) WITH $($w.Var)"
        }
    }
    $types[$fb.Name] = @{xml=$fb; ports=$ports}
}
# EAE reads the per-symbol configuration separately from the FB type.
# Reject malformed metadata and a diagnostic event wired as a transition.
foreach ($suffix in 'offline','opcua') {
    $metadata=New-Object System.Xml.XmlDocument
    $metadata.Load("$iec\resource_agent\resource_agent_HMI.$suffix.xml")
    foreach ($n in 1..8) {
        $key="DB3000000000000$n"
        Assert-AgentCondition ($metadata.SelectNodes("/*/*[@ID='$key' or @UID='$key']").Count -eq 1) "$suffix metadata for $key"
    }
}
$graph=$types.anomally_detection.xml.BasicFB.ECC
Assert-AgentCondition ($graph.SelectNodes("ECTransition[@Condition='COMPLETED' or @Condition='STATUS_UPDATE']").Count -eq 0) 'specific ECC confirmations'
$afterPrepare=@($graph.SelectNodes("ECTransition[@Source='INITIATE_CALL']"))
Assert-AgentCondition ($afterPrepare.Count -eq 1 -and $afterPrepare[0].Destination -eq 'ISSUE_CFP') 'direct issue after preparation'
[xml]$mapping = Get-Content -LiteralPath "$hmi\resource_agent_sDefault.cnv.xml" -Raw
foreach ($symbol in $mapping.SelectNodes('/Mapping/Inputs/Input | /Mapping/Outputs/Output')) {
    $decl = $types.resource_agent_HMI.xml.SelectSingleNode("//VarDeclaration[@Name='$($symbol.Name)']")
    Assert-AgentCondition ($decl.Type -ceq $symbol.Type) "HMI datatype $($symbol.Name)"
}

# Vendor generic ports are absent from the local FBT list. Resolve each
# NODE_ID through its converter and check the matching VALUE against the server.
$uaTypes = @{Double='LREAL'; Int32='DINT'; Boolean='BOOL'; String='STRING'}
$nodes = Import-Csv (Join-Path $PSScriptRoot '..\..\OPC_UA_IO.csv')
$network = $types.production_station.xml.FBNetwork
foreach ($mode in 'READ','WRITE') {
    $block = $network.SelectSingleNode("./FB[starts-with(@Type,'OPCUA_${mode}_')]")
    $prefix = '$' + $block.ID + '.'
    $params = $block.SelectSingleNode("./Attribute[@Name='Configuration.GenericFBType.InterfaceParams']").Value
    $values = $params.Split(':')[-1].Split(',')
    $count = if ($mode -eq 'READ') {18} else {2}
    Assert-AgentCondition ($values.Count -eq $count) "$mode port count"
    for ($i=1; $i -le $count; $i++) {
        $wire = $network.SelectSingleNode("./DataConnections/Connection[@Destination='${prefix}NODE_ID$i']")
        $converter = $wire.Source.TrimStart('$').Split('.')[0]
        $address = $network.SelectSingleNode("./FB[@ID='$converter']/Parameter").Value.Trim("'")
        $node = @($nodes | Where-Object {$_.NodeId -eq $address})
        Assert-AgentCondition ($node.Count -eq 1 -and $node[0].ClientAccess -like "*$mode*") "$mode NODE_ID$i $address"
        $expected = $uaTypes[$node[0].'OPC UA type']
        Assert-AgentCondition ($values[$i-1] -ceq $expected) "$mode VALUE$i $address requires $expected"
        $side = if ($mode -eq 'READ') {'Source'} else {'Destination'}
        $other = if ($mode -eq 'READ') {'Destination'} else {'Source'}
        $links = $network.SelectNodes("./DataConnections/Connection[@$side='${prefix}VALUE$i']")
        Assert-AgentCondition ($links.Count -gt 0) "$mode VALUE$i disconnected"
        if ($mode -eq 'READ' -and $i -eq 18) {
            $stationWire=$network.SelectSingleNode("./DataConnections/Connection[@Destination='`$${converter}.705A0E26A648A0BC']")
            Assert-AgentCondition ($stationWire.Source -ceq '$08BE13B40F35A778') 'NextTask converter station input'
            Assert-AgentCondition ($links.Destination -contains '$467E30BDC30087B2.0E70FE8E91FA43D2') 'VALUE18 to Sample.NextTask'
            $ind=$network.SelectSingleNode("./EventConnections/Connection[@Source='${prefix}IND' and @Destination='`$467E30BDC30087B2.A23CFFD84CC2380B']")
            Assert-AgentCondition ($null -ne $ind) 'read IND triggers Sample.SAMPLE'
            foreach ($id in 1..5) {
                $resolved=$address.Remove(23,1).Insert(23,"$id")
                Assert-AgentCondition ($resolved -ceq "ns=2;s=Conveyor.Station$id.NextTask" -and
                    $nodes.NodeId -contains $resolved) "station $id NextTask address"
            }
        }
        foreach ($link in $links) {
            $parts = $link.$other.TrimStart('$').Split('.')
            $type = if ($parts.Count -eq 1) {'production_station'} else {
                $instance=$network.SelectSingleNode("./FB[@ID='$($parts[0])']")
                if ($instance) { $instance.Type } else { $types.production_station.ports[$parts[0]].Type }
            }
            $port = $types[$type].ports[$parts[-1]]
            Assert-AgentCondition ($port.Type.Split('[')[0] -ceq $expected) "$mode VALUE$i -> $type.$($port.Name)"
        }
    }
    Write-Output "Validated $count OPC UA $mode ports against OPC_UA_IO.csv"
}
# HMI symbols use plain STRING. IEC storage on the opposite side of each
# connection still has an explicit capacity for the protocol payload.
$symbolStrings = @{NextTask=120; RxDelayedID=32; TxDelayedID=32; RxTaskID=32; TxTaskID=32; DecisionText=160; AgentStatus=48; LastResult=48}
foreach ($key in $symbolStrings.Keys) {
    $decl = $types.resource_agent_HMI.xml.SelectSingleNode("//VarDeclaration[@Name='$key']")
    $symbol = $mapping.SelectSingleNode("//Input[@Name='$key'] | //Output[@Name='$key']")
    Assert-AgentCondition ($decl.Type -ceq 'STRING' -and $symbol.Type -ceq 'STRING') "HMI STRING $key"
}
$bindings=Get-Content "$hmi\resource_agent.event.cs" -Raw
$functions=Get-Content "$hmi\resource_agent_sDefault.cnv.cs" -Raw
foreach ($flag in 'AllRepliesReceived','RepliesPending','DeadlineReached') {
    $iface=$types.resource_agent_HMI.xml.InterfaceList
    Assert-AgentCondition ($iface.SelectSingleNode("OutputVars/VarDeclaration[@Name='$flag']").Type -ceq 'BOOL') "collection flag $flag"
    Assert-AgentCondition ($mapping.SelectSingleNode("//Output[@Name='$flag']").Type -ceq 'BOOL') "symbol flag $flag"
    foreach ($evt in 'RESET_DONE','CALL_PREPARED','COLLECTION_COMPLETE','STATUS_UPDATE') {
        Assert-AgentCondition ($null -ne $iface.SelectSingleNode("EventOutputs/Event[@Name='$evt']/With[@Var='$flag']")) "$evt WITH $flag"
    }
}
foreach ($side in 'EventInputs','EventOutputs') {
    $events = @($types.resource_agent_HMI.xml.InterfaceList.$side.Event | Select-Object -Skip 1)
    $symbolsList = @($mapping.Mapping.$side.Event)
    Assert-AgentCondition ($events.Count -eq $symbolsList.Count) "HMI $side count"
    for ($i=0; $i -lt $events.Count; $i++) {
        $event=$events[$i]
        $fields=($event.SelectNodes('./With') | ForEach-Object {$_.Var}) -join ';'
        Assert-AgentCondition ($event.Name -ceq $symbolsList[$i].Name -and $fields -ceq $symbolsList[$i].InnerText) "HMI $side $i"
        $n=$event.Name
        if ($side -eq 'EventInputs') {
            Assert-AgentCondition ($bindings.Contains("case ${i}: ${n}_Fired(") -and $bindings.Contains("if (${n}_Fired != null) AttachEventInput($i);")) "callback $n"
            Assert-AgentCondition ($functions.Contains("${n}_Fired +=")) "handler $n"
        } else {
            $method = [regex]::Match($bindings, "FireEvent_$n\([^)]*\)\s*\{[^;]*?FireEvent\((\d+), new object\[\] \{([^}]*)\}")
            Assert-AgentCondition ($method.Success -and [int]$method.Groups[1].Value -eq $i -and
               ($method.Groups[2].Value -replace '\s','').Replace(',',';') -ceq $fields) "output index and fields $n"
        }
    }
}

function Test-AgentNetwork($net, $outer, $name) {
    $instances = @{}
    foreach ($instance in $net.SelectNodes("./*[local-name()='FB']")) {
        $instances[$instance.ID] = $instance
    }
    foreach ($link in $net.SelectNodes("./*/*[local-name()='Connection']")) {
        $dataTypes = @()
        foreach ($side in 'Source','Destination') {
            $pair = $link.$side.TrimStart('$').Split('.')
            $t = $outer
            if ($pair.Count -eq 2) {
                if ($name -eq 'sysres' -and $pair[0] -eq 'START') {continue}
                if ($instances.ContainsKey($pair[0])) { $t = $instances[$pair[0]].Type }
                else {
                    $adapterPort = $types[$outer].ports[$pair[0]]
                    Assert-AgentCondition ($adapterPort.Type -in 'StationAgentCommunication','NegotiationPeer') "$name $($link.$side)"
                    $t = $adapterPort.Type
                }
                if (!$types.ContainsKey($t)) {continue} # Vendor standard library block
            }
            $port = $types[$t].ports[$pair[-1]]
            Assert-AgentCondition ($null -ne $port) "$name $t $($link.$side)"
            $input = ($side -eq 'Destination') -xor ($pair.Count -eq 1)
            $group = if ($t -eq 'NegotiationPeer') {
                if ($link.ParentNode.LocalName -eq 'EventConnections') {
                    if ($input) {'EventOutputs'} else {'EventInputs'}
                } else {
                    if ($input) {'OutputVars'} else {'InputVars'}
                }
            } elseif ($t -eq 'StationAgentCommunication') {
                if ($link.ParentNode.LocalName -eq 'EventConnections') {'EventOutputs'} else {'OutputVars'}
            } elseif ($link.ParentNode.LocalName -eq 'AdapterConnections') {
                if ($pair.Count -eq 1) {'AdapterOutputs'} elseif ($input) {'Sockets'} else {'Plugs','AdapterOutputs'}
            } elseif ($link.ParentNode.LocalName -eq 'EventConnections') {
                if ($input) {'EventInputs'} else {'EventOutputs'}
            } else {
                if ($input) {'InputVars'} else {'OutputVars'}
            }
            Assert-AgentCondition ($port.ParentNode.LocalName -in $group) "$name direction $($link.$side)"
            if ($port.Type) {
                if ($t -eq 'backlog_HMI' -and $port.Name -eq 'Output' -and $port.Type -eq 'STRING') {
                    $dataTypes += 'STRING[160]'
                } elseif ($port.Name -eq 'ProcessingID' -and $port.Type -eq 'STRING') {
                    # EAE compiler default for the existing station ID port
                    $dataTypes += 'STRING[15]'
                } elseif ($t -eq 'resource_agent_HMI' -and $symbolStrings.ContainsKey($port.Name)) {
                    $dataTypes += "STRING[$($symbolStrings[$port.Name])]"
                } else {
                    if ($t -eq 'production_station' -and $port.Name -eq 'NextTask') {
                        Assert-AgentCondition ($port.Type -eq 'STRING') 'station NextTask'
                        $dataTypes += 'STRING[120]'
                    } else {
                        $dataTypes += $port.Type
                    }
                }
            }
        }
        if ($dataTypes.Count -eq 2) {
            Assert-AgentCondition ($dataTypes[0] -eq $dataTypes[1]) "$name type $($link.Source) $($link.Destination)"
        }
    }
    Write-Output "Validated $name connections"
}
foreach ($t in 'resource_agent','production_station','backlog') {
    Test-AgentNetwork $types[$t].xml.FBNetwork $t $t
}
# Source-only links can pass while a previous adapter binary is still in use.
[xml]$manifest=Get-Content -Raw -LiteralPath "$iec\IEC61499.dfbproj"
$items=$manifest.SelectNodes("//*[local-name()='Compile']")
Assert-AgentCondition ($items.Include -contains 'NegotiationPeer.adp' -and $items.Include -notcontains 'AgentCommunication.adp') 'peer adapter project entry'
$peer=$types.NegotiationPeer.xml
Assert-AgentCondition ($peer.GUID -and $peer.GUID -ne '8aeabea4-4724-4e20-8fee-694ea1d8f196') 'peer adapter identity'
$members=@($peer.InterfaceList.SelectNodes('./*/*'))
Assert-AgentCondition ($members.Count -eq 32 -and ($members.ID | Sort-Object -Unique).Count -eq 32) 'distinct peer adapter IDs'
$cache=Join-Path $iec 'obj\Verify\NegotiationPeer.bin'
if (Test-Path -LiteralPath $cache) {
    $compiled=[Text.Encoding]::ASCII.GetString([IO.File]::ReadAllBytes($cache))
    foreach ($member in $members) {
        Assert-AgentCondition ($compiled.Contains($member.ID)) "cached peer adapter lacks $($member.Name) ID $($member.ID)"
    }
}
$plug=$types.resource_agent.xml.InterfaceList.Plugs.AdapterDeclaration
$sockets=$types.OTMessageBus.xml.InterfaceList.Sockets.AdapterDeclaration
Assert-AgentCondition ($plug.Type -ceq 'NegotiationPeer' -and $sockets.Count -eq 5) 'peer plug and five sockets'
foreach ($socket in $sockets) {
    Assert-AgentCondition ($socket.Type -ceq $plug.Type) "peer adapter type at $($socket.Name)"
}
# The event replay joins like-named signals. Verify that the deployed CAT
# really carries each signal between these ports, including explicit aliases.
$agentNet=$types.resource_agent.xml.FBNetwork
function Assert-ControlLink($from,$sourceName,$to,$destName) {
    $a=$agentNet.SelectSingleNode("./FB[@Name='$from']")
    $b=$agentNet.SelectSingleNode("./FB[@Name='$to']")
    $ap=$types[$a.Type].xml.SelectSingleNode("./InterfaceList/*/*[@Name='$sourceName']")
    $bp=$types[$b.Type].xml.SelectSingleNode("./InterfaceList/*/*[@Name='$destName']")
    $src='$'+$a.ID+'.'+$ap.ID
    $dst='$'+$b.ID+'.'+$bp.ID
    $links=$agentNet.SelectNodes("./*/Connection[@Source='$src' and @Destination='$dst']")
    Assert-AgentCondition ($links.Count -eq 1) "$from.$sourceName -> $to.$destName"
}
$control=$types.anomally_detection.xml.InterfaceList
Assert-AgentCondition ($agentNet.FB.Count -eq 2) 'exactly two functional blocks inside resource_agent'
Assert-AgentCondition ($control.SelectNodes('InputVars/VarDeclaration').Count -eq 3) 'only three control flags on supervisor'
Assert-ControlLink IThis INITO Supervisor INIT
foreach ($flag in 'CallActive','DeviationActive','HasProvider') {
    Assert-ControlLink IThis $flag Supervisor $flag
    Assert-AgentCondition ($control.SelectSingleNode("InputVars/VarDeclaration[@Name='$flag']").Type -eq 'BOOL') "supervisor BOOL $flag"
}
foreach ($evt in $control.EventInputs.Event) {
    if ($evt.Name -ne 'INIT') { Assert-ControlLink IThis $evt.Name Supervisor $evt.Name }
    foreach ($field in $evt.SelectNodes('With')) {
        $pair = $types.resource_agent_HMI.xml.SelectSingleNode("InterfaceList/EventOutputs/Event[@Name='$($evt.Name)']/With[@Var='$($field.Var)']")
        Assert-AgentCondition ($null -ne $pair) "missing HMI WITH $($evt.Name) $($field.Var)"
    }
}
foreach ($evt in $control.EventOutputs.Event) {
    if ($evt.Name -ne 'STATUS_IND') { Assert-ControlLink Supervisor $evt.Name IThis $evt.Name }
}
$cat=$types.resource_agent.xml
$h=$agentNet.SelectSingleNode("./FB[@Name='IThis']").ID
function Get-AgentMember($t,$member) {
    $id=$types[$t].xml.SelectSingleNode("./InterfaceList/*/*[@Name='$member']").ID
    Assert-AgentCondition ($null -ne $id) "$t.$member"
    return $id
}
function Test-AgentWire($a,$b) {
    $src='$'+$a
    $dst='$'+$b
    Assert-AgentCondition ($agentNet.SelectNodes("./*/Connection[@Source='$src' and @Destination='$dst']").Count -eq 1) "$src -> $dst"
}
$comm=Get-AgentMember resource_agent Communication
$sample=Get-AgentMember resource_agent Sample
foreach ($name in 'SAMPLE','RECEIVE_CALL','RECEIVE_REPLY') {
    $src=@{SAMPLE='SAMPLE';RECEIVE_CALL='CAPABILITY_IND';RECEIVE_REPLY='PROPOSAL_IND'}[$name]
    $type=if ($name -eq 'SAMPLE') {'StationAgentCommunication'} else {'NegotiationPeer'}
    $ad=if ($name -eq 'SAMPLE') {$sample} else {$comm}
    Test-AgentWire "$ad.$(Get-AgentMember $type $src)" "$h.$(Get-AgentMember resource_agent_HMI $name)"
    foreach ($field in $types.resource_agent_HMI.xml.SelectNodes("//Event[@Name='$name']/With")) {
        $n=$field.Var
        $a=if ($n -in 'StationID','TolerancePct') {Get-AgentMember resource_agent $n} else {"$ad.$(Get-AgentMember $type $n)"}
        Test-AgentWire $a "$h.$(Get-AgentMember resource_agent_HMI $n)"
    }
}
foreach ($n in 'REQUEST_CAPABILITY','SUBMIT_PROPOSAL') {
    $src=if ($n -eq 'REQUEST_CAPABILITY') {$n} else {'SUBMIT_OFFER'}
    Test-AgentWire "$h.$(Get-AgentMember resource_agent_HMI $src)" "$comm.$(Get-AgentMember NegotiationPeer $n)"
    foreach ($w in $types.NegotiationPeer.xml.SelectNodes("//Event[@Name='$n']/With")) {
        Test-AgentWire "$h.$(Get-AgentMember resource_agent_HMI $w.Var)" "$comm.$(Get-AgentMember NegotiationPeer $w.Var)"
    }
}
Test-AgentWire "$h.$(Get-AgentMember resource_agent_HMI DECISION)" (Get-AgentMember resource_agent DECISION)
Test-AgentWire "$h.$(Get-AgentMember resource_agent_HMI DecisionText)" (Get-AgentMember resource_agent Reassignment)
Write-Output 'Verified two-block CAT, named HMI commands, sample and bidirectional peer adapters'
foreach ($ext in 'syslay','sysres') {
    $file = Get-ChildItem -LiteralPath "$iec\System" -Recurse -Filter "*.$ext" | Select-Object -First 1
    [xml]$doc = Get-Content -LiteralPath $file.FullName -Raw
    $schema = if ($ext -eq 'syslay') {'Layer'} else {'Resource'}
    $doc.Schemas.XmlResolver = New-Object System.Xml.XmlUrlResolver
    $null = $doc.Schemas.Add('https://www.se.com/LibraryElements', "$StudioBin\..\data\Schemas\System\$schema.xsd")
    $doc.Validate($null)
    $net = $doc.DocumentElement.FirstChild
    Test-AgentNetwork $net '' $ext
    $agents = $net.SelectNodes("./*[local-name()='FB' and @Type='resource_agent']")
    Assert-AgentCondition ($agents.Count -eq 5) "$ext agent count"
    $bus = $net.SelectSingleNode("./*[local-name()='FB' and @Type='OTMessageBus']")
    Assert-AgentCondition ($null -ne $bus) "$ext peer bus"
    $wires = $net.SelectNodes("./*/*[local-name()='Connection']")
    function Assert-AgentLink($source, $dest) {
        $matchesFound = @($wires | Where-Object {$_.Source -ceq ('$'+$source) -and $_.Destination -ceq ('$'+$dest)})
        Assert-AgentCondition ($matchesFound.Count -eq 1) "$ext $source -> $dest"
    }
    $gate = $net.SelectSingleNode("./*[@Type='backlog']")
    $g = $gate.ID
    $address = $gate.SelectSingleNode('./*[local-name()="Parameter" and @Name="$56E3A6844466A110"]').Value.Trim("'")
    Assert-AgentCondition ($address -eq 'ns=2;s=Conveyor.Backlog.Reassignment' -and ($nodes.NodeId -contains $address)) "$ext shared address"
    $clock = $net.SelectSingleNode("./*[@Name='Station_1']").ID
    foreach ($index in 1..3) {
        Assert-AgentLink "$clock.BC1100000000000$index" "$($bus.ID).DB4000000000000$index"
    }
    Assert-AgentLink "$clock.BC11000000000001" "$g.A2F5FD53E770FF4B"
    Assert-AgentLink "$clock.BC11000000000002" "$g.89321CBB3B029B0A"
    Assert-AgentLink "$clock.BC11000000000003" "$g.83CB3217327005EF"
    foreach ($agent in $agents) {
        $n=[int]$agent.Name.Split('_')[-1]
        $a=$agent.ID
        $station = $net.SelectSingleNode("./*[@Name='Station_$n']")
        foreach ($entry in @(@($agent,'AB01000000000004'),@($station,'08BE13B40F35A778'))) {
            $param = $entry[0].SelectSingleNode('./*[local-name()="Parameter" and @Name="$'+$entry[1]+'"]')
            Assert-AgentCondition ($param.Value -ceq "$n") "$ext $($entry[0].Name) station ID $n"
        }
        Assert-AgentLink "$a.AC10000000000001" "$($bus.ID).AC4000000000000$n"
        $eventID=$types.backlog.xml.SelectSingleNode("//Event[@Name='SUBMIT$n']").ID
        $dataID=$types.backlog.xml.SelectSingleNode("//VarDeclaration[@Name='Decision$n']").ID
        Assert-AgentLink "$a.AB01000000000003" "$g.$eventID"
        Assert-AgentLink "$a.AB01000000000017" "$g.$dataID"
        Assert-AgentLink "$($station.ID).467E30BDC30087B2" "$a.D5DD1621BBD127BE"
    }
}
$ext='backlog'
$wires=$types.backlog.xml.FBNetwork.SelectNodes('./*/*[local-name()="Connection"]')
$g='3C263BB73921C5CE'
$reader='10E0DC5A0F0C4DDB'
$writer='1012EB71D7AD8C49'
foreach ($n in 1..5) {
    foreach ($member in "SUBMIT$n","Decision$n") {
        Assert-AgentLink (Get-AgentMember backlog $member) "$g.$(Get-AgentMember BacklogDispatch $member)"
    }
}
Assert-AgentLink "$g.AC5000000000000A" "$reader.REQ"
Assert-AgentLink "$reader.CNF" "$g.AC50000000000003"
Assert-AgentLink "$reader.VALUE1" "$g.AC5000000000000E"
Assert-AgentLink "$g.AC5000000000000B" "$writer.REQ"
Assert-AgentLink "$writer.CNF" "$g.AC50000000000004"
Assert-AgentLink "$g.AC50000000000016" "$writer.VALUE1"
Assert-AgentLink "A2F5FD53E770FF4B" "$g.AC50000000000002"
Assert-AgentCondition (-not ($wires.Destination -contains ('$'+$reader+'.START'))) 'unexpected cyclic backlog read'
[xml]$adapter = Get-Content -Raw -LiteralPath "$iec\NegotiationPeer.adp"
$ad = $adapter.DocumentElement.InterfaceList
foreach ($dir in 'Rx','Tx') {
    $vars = if ($dir -eq 'Rx') {$ad.InputVars} else {$ad.OutputVars}
    foreach ($v in $vars.VarDeclaration) {
        $h = $types.resource_agent_HMI.xml.SelectSingleNode("//VarDeclaration[@Name='$($v.Name)']")
        Assert-AgentCondition ($h.Type -ceq $v.Type.Split('[')[0]) "typed adapter $($v.Name)"
    }
}
$busXml = $types.OTMessageBus.xml
foreach ($n in 1..5) {
    $actions = @($busXml.SelectSingleNode("//ECState[@Name='ASK_$n']").ECAction.Output)
    Assert-AgentCondition ($actions.Count -eq 1 -and $actions[0] -eq "Station$n.CAPABILITY_IND") "one request per dispatch $n"
    $st = $busXml.SelectSingleNode("//Algorithm[@Name='Ask$n']/ST").InnerText
    Assert-AgentCondition ($st.Contains("Station$n.RxEnergyWh := ActiveEnergyWh;")) "independent energy $n"
    Assert-AgentCondition ($busXml.SelectSingleNode("//ECState[@Name='DELIVER_$n']").ECAction.Output -eq "Station$n.PROPOSAL_IND") "one reply to $n"
}
# Load each modified IEC type through EAE's own library element serializer.
$null = [Reflection.Assembly]::LoadFrom("$StudioBin\EngineeringData.dll")
$serializer = New-Object NxtControl.Automation.Engineering.LibraryElementXmlSerializer
foreach ($relative in 'StationAgentCommunication.adp','production_station\production_station.fbt',
                       'backlog\backlog.fbt','NegotiationPeer.adp','resource_agent\resource_agent.fbt','resource_agent\resource_agent_HMI.fbt',
                       'anomally_detection.fbt','OTMessageBus.fbt','BacklogDispatch.fbt') {
    $source = Join-Path $iec $relative
    $stream = [IO.File]::OpenRead($source)
    try {
        $element = $serializer.Deserialize($source, $stream)
        Assert-AgentCondition ($element.Name -ceq [IO.Path]::GetFileNameWithoutExtension($source)) "$relative type name"
    } finally { $stream.Dispose() }
}
Write-Output 'Loaded all nine IEC types through the EAE serializer and validated both system XML schemas.'
Write-Output 'Source checks only. Verify and build the application in EAE before running.'
