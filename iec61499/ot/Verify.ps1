param(
    [string]$StudioBin = 'C:\Program Files\Schneider Electric\EcoStruxure Automation Expert - Buildtime 25.0\Studio\bin',
    [string]$Project = (Join-Path $PSScriptRoot '..\..\EAE_solution')
)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path $Project).Path
$iec = Join-Path $root IEC61499
$hmi = Join-Path $root HMI\Agent_1
$framework = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319'
$out = Join-Path ([IO.Path]::GetTempPath()) ('AgentCheck-' + [Guid]::NewGuid().ToString())
[IO.Directory]::CreateDirectory($out) | Out-Null
$refs = @("/reference:$StudioBin\NxtControl.GuiFramework.dll", "/reference:$StudioBin\NxtControl.ComponentModel.dll",
          "/reference:$framework\netstandard.dll", '/reference:System.Windows.Forms.dll', '/reference:System.Drawing.dll')
$sources = (Get-ChildItem -LiteralPath $hmi -Filter *.cs).FullName
& "$framework\csc.exe" /nologo /target:exe "/resource:$hmi\AgentPlan.txt,Agent_1.Plan" "/out:$out\AgentChecks.exe" $refs $sources "$PSScriptRoot\AgentChecks.cs"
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
Get-ChildItem -LiteralPath $iec -Filter '*.fbt' -File -Recurse | ForEach-Object {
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
[xml]$mapping = Get-Content -LiteralPath "$hmi\Agent_1_sDefault.cnv.xml" -Raw
foreach ($symbol in $mapping.SelectNodes('/Mapping/Inputs/Input | /Mapping/Outputs/Output')) {
    $decl = $types.Agent_1_HMI.xml.SelectSingleNode("//VarDeclaration[@Name='$($symbol.Name)']")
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
    $count = if ($mode -eq 'READ') {17} else {2}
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
        foreach ($link in $links) {
            $parts = $link.$other.TrimStart('$').Split('.')
            $type = if ($parts.Count -eq 1) {'production_station'} else {
                $network.SelectSingleNode("./FB[@ID='$($parts[0])']").Type
            }
            $port = $types[$type].ports[$parts[-1]]
            Assert-AgentCondition ($port.Type -ceq $expected) "$mode VALUE$i -> $type.$($port.Name)"
        }
    }
    Write-Output "Validated $count OPC UA $mode ports against OPC_UA_IO.csv"
}
# HMI symbols use plain STRING. IEC storage on the opposite side of each
# connection still has an explicit capacity for the protocol payload.
$symbolStrings = @{NextTask=120; response_from_other_agent=240; TxMessage=240; DecisionText=160; AgentStatus=48}
foreach ($key in $symbolStrings.Keys) {
    $decl = $types.Agent_1_HMI.xml.SelectSingleNode("//VarDeclaration[@Name='$key']")
    $symbol = $mapping.SelectSingleNode("//Input[@Name='$key'] | //Output[@Name='$key']")
    Assert-AgentCondition ($decl.Type -ceq 'STRING' -and $symbol.Type -ceq 'STRING') "HMI STRING $key"
}
foreach ($side in 'EventInputs','EventOutputs') {
    $event = $types.Agent_1_HMI.xml.InterfaceList.$side.Event[1]
    Assert-AgentCondition (($event.With.Var -join ';') -ceq $mapping.Mapping.$side.Event.InnerText) "HMI $side"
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
                Assert-AgentCondition $instances.ContainsKey($pair[0]) "$name $($link.$side)"
                $t = $instances[$pair[0]].Type
                if (!$types.ContainsKey($t)) {continue} # Vendor standard library block
            }
            $port = $types[$t].ports[$pair[-1]]
            Assert-AgentCondition ($null -ne $port) "$name $t $($link.$side)"
            $input = ($side -eq 'Destination') -xor ($pair.Count -eq 1)
            $group = if ($link.ParentNode.LocalName -eq 'EventConnections') {
                if ($input) {'EventInputs'} else {'EventOutputs'}
            } else {
                if ($input) {'InputVars'} else {'OutputVars'}
            }
            Assert-AgentCondition ($port.ParentNode.LocalName -eq $group) "$name direction $($link.$side)"
            if ($port.Type) {
                if ($t -eq 'Agent_1_HMI' -and $symbolStrings.ContainsKey($port.Name)) {
                    $dataTypes += "STRING[$($symbolStrings[$port.Name])]"
                } else {
                    $dataTypes += $port.Type
                }
            }
        }
        if ($dataTypes.Count -eq 2) {
            Assert-AgentCondition ($dataTypes[0] -eq $dataTypes[1]) "$name type $($link.Source) $($link.Destination)"
        }
    }
    Write-Output "Validated $name connections"
}
foreach ($t in 'Agent_1','production_station') {
    Test-AgentNetwork $types[$t].xml.FBNetwork $t $t
}
foreach ($ext in 'syslay','sysres') {
    $file = Get-ChildItem -LiteralPath "$iec\System" -Recurse -Filter "*.$ext" | Select-Object -First 1
    [xml]$doc = Get-Content -LiteralPath $file.FullName -Raw
    $net = $doc.DocumentElement.FirstChild
    Test-AgentNetwork $net '' $ext
    $agents = $net.SelectNodes("./*[local-name()='FB' and @Type='Agent_1']")
    Assert-AgentCondition ($agents.Count -eq 5) "$ext agent count"
    $bus = $net.SelectSingleNode("./*[local-name()='FB' and @Type='OTMessageBus']")
    Assert-AgentCondition ($null -ne $bus) "$ext peer bus"
    foreach ($agent in $agents) {
        $id = '$' + $agent.ID + '.'
        $links = $net.SelectNodes("./*[local-name()='EventConnections']/*[local-name()='Connection']")
        Assert-AgentCondition (@($links | Where-Object {$_.Destination.StartsWith($id)}).Count -eq 3) "$ext agent INIT/REQ/RX"
        Assert-AgentCondition (@($links | Where-Object {$_.Source.StartsWith($id)}).Count -eq 1) "$ext agent TX"
    }
}
Write-Output 'Source checks only. Verify and build the application in EAE before running.'
