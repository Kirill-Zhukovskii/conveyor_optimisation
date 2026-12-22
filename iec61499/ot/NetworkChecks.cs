using System;
using HMI.Main.Symbols.resource_agent;

// Verify.ps1 translates the actual OTMessageBus ECC and ST into this class.
// Only the adapter boundary is simulated. Each IND copies its own WITH data.
partial class BusTrace
{
    internal Action<int,PeerData> Deliver;
    internal int requests, responses;

    PeerPort Port(int id)
    {
        return new[]{null,Station1,Station2,Station3,Station4,Station5}[id];
    }

    internal void Tick(double time, int error=0) { StationError=error; TimeMin=time; OTMessageBusStep("TICK"); }

    internal void Send(int id, PeerData p)
    {
        var port=Port(id);
        port.TxOriginID=p.OriginID;
        port.TxTaskID=p.TaskID;
        port.TxIssuedMin=p.IssuedMin;
        if (p.Kind==PeerData.Request)
        {
            port.TxDelayedID=p.DelayedID;
            port.TxWorkpieceType=p.WorkpieceType;
            port.TxEnergyWh=p.EnergyWh;
            port.TxReleaseMin=p.ReleaseMin;
            port.TxDeadlineMin=p.DeadlineMin;
            OTMessageBusStep("Station"+id+".REQUEST_CAPABILITY");
        }
        else
        {
            port.TxProviderID=p.ProviderID;
            port.TxFreeSlots=p.FreeSlots;
            port.TxPowerW=p.PowerW;
            port.TxServiceMin=p.ServiceMin;
            port.TxAvailable=p.Available;
            port.TxFinishMin=p.FinishMin;
            OTMessageBusStep("Station"+id+".SUBMIT_PROPOSAL");
        }
        if (OTMessageBusState!="START") throw new Exception("Bus stopped in "+OTMessageBusState);
    }

    // Observe the actual ECAction outputs. Each provider sees one request
    // and its reply reaches the caller before the next request can start.
    internal static void CheckSequence()
    {
        var b = new BusTrace();
        string log = "";
        b.Deliver = (id,p) => {
            if (p.Kind==PeerData.Request)
            {
                if (p.DelayedID!="WP006" || p.EnergyWh!=100 || p.WorkpieceType!=1 ||
                    p.TaskID!="JOB"+p.OriginID) throw new Exception("Corrupt queued request");
                log+=" Q"+id;
            }
            else
            {
                if (p.PowerW!=400 || p.ServiceMin!=15 || p.FreeSlots!=2)
                    throw new Exception("Capacity payload lost");
                log+=" R"+p.ProviderID;
            }
        };
        Action<int,double> start=(id,end)=>b.Send(id,new PeerData {Kind=PeerData.Request,
            OriginID=id,DelayedID="WP006",TaskID="JOB"+id,WorkpieceType=1,
            EnergyWh=100,ReleaseMin=31,IssuedMin=12,DeadlineMin=end});
        Action<int,double> reply=(id,t)=>b.Send(id,new PeerData {Kind=PeerData.Proposal,
            ProviderID=id,OriginID=1,TaskID="JOB1",IssuedMin=t,Available=id!=2,
            PowerW=400,ServiceMin=15,FreeSlots=2,FinishMin=66.4});
        b.Tick(12); start(1,17); start(4,22); start(3,21);
        reply(3,12); reply(2,11); b.Tick(12);
        if (log!=" Q2") throw new Exception("Expected exactly one provider, got "+log);
        reply(2,12); reply(2,12); reply(3,12); reply(4,12); reply(5,12);
        if (log!=" Q2 R2 Q3 R3 Q4 R4 Q5 R5 Q1" || b.Origin!=4)
            throw new Exception("Wrong FIFO or duplicate provider "+log);
        b.Tick(22.1,1);
        if (b.Origin!=4) throw new Exception("Bad quality clock advanced queue");
        b.Tick(22.1);
        if (b.Waiting || b.Origin!=0 || b.requests!=5) throw new Exception("Expired queued call");
        b.Tick(0); b.Tick(12); start(1,15); start(2,22);
        b.Tick(15); b.Tick(15);
        if (b.Origin!=1 || b.Provider!=2) throw new Exception("Paused time consumed");
        b.Tick(15.05); reply(2,12);
        if (b.Origin!=2 || b.Provider!=1 || !b.Waiting || b.responses!=4)
            throw new Exception("Silent provider blocked next call or late packet accepted");
        b.Tick(0);
        if (b.Waiting || b.Origin!=0) throw new Exception("Rewind did not release bus");
        Console.WriteLine("Sequential trace Q2 R2 Q3 R3 Q4 R4 Q5 R5 passed with FIFO, refusals, duplicates, timeout and rewind.");
    }

    void Emit(string name)
    {
        int id=name[7]-'0';
        var port=Port(id);
        var p=new PeerData {OriginID=port.RxOriginID,TaskID=port.RxTaskID,IssuedMin=port.RxIssuedMin};
        if (name.EndsWith(".CAPABILITY_IND"))
        {
            ++requests;
            p.Kind=PeerData.Request;
            p.DelayedID=port.RxDelayedID;
            p.WorkpieceType=port.RxWorkpieceType;
            p.EnergyWh=port.RxEnergyWh;
            p.ReleaseMin=port.RxReleaseMin;
            p.DeadlineMin=port.RxDeadlineMin;
        }
        else
        {
            if (!name.EndsWith(".PROPOSAL_IND") || p.OriginID!=id) throw new Exception("Misrouted "+name);
            ++responses;
            p.Kind=PeerData.Proposal;
            p.PowerW=port.RxPowerW;
            p.FreeSlots=port.RxFreeSlots;
            p.ServiceMin=port.RxServiceMin;
            p.ProviderID=port.RxProviderID;
            p.Available=port.RxAvailable;
            p.FinishMin=port.RxFinishMin;
        }
        Deliver(id,p);
    }
}

partial class EccTrace
{
    const string Fourth="WP004|1|100|46|-1";

    // Keep five independent symbols, one bus and one dispatcher alive across faults.
    sealed class Line
    {
        internal readonly EccTrace[] nodes=new EccTrace[6];
        internal readonly BacklogTrace gate=new BacklogTrace();
        internal readonly BusTrace bus=new BusTrace();
        internal readonly string[] work=new string[6];
        internal readonly int[] buffer=new int[6];
        internal readonly double[] remaining={0,60,60,60,60,60};
        internal readonly string[] localNext=new string[6];
        readonly int[] power={0,100,150,200,400,300};

        internal Line()
        {
            for (int i=1;i<=5;i++) nodes[i]=new EccTrace(i,gate,bus);
            bus.Deliver=(id,p)=>nodes[id].SignalToEcc(nodes[id].agent.Receive(p));
        }

        internal void Scan(double time,string task)
        {
            bus.Tick(time);
            gate.TimeMin=time;
            gate.Send("TICK");
            for (int i=1;i<=5;i++)
            {
                var e=nodes[i];
                e.SignalToEcc(e.agent.Sample(new Measurement {Station=i,Time=time,
                    Processing=work[i]??"",Busy=work[i]!=null,Remaining=work[i]==null?0:remaining[i],
                    Type=1,Power=power[i],Capacity=3,Buffer=buffer[i],Quality=true,Tolerance=10,NextTask=localNext[i]??task}));
            }
            for (int step=0;step<250;step++)
            {
                bool ran=false;
                for (int i=1;i<=5;i++)
                {
                    if (nodes[i].commands.Count==0) continue;
                    nodes[i].Step();
                    ran=true;
                }
                if (!ran)
                {
                    for (int i=1;i<=5;i++)
                    {
                        var e=nodes[i];
                        e.Expect(!e.Busy && !e.agent.QueueOverflow && e.agent.Queued==0 &&
                            e.anomally_detectionState=="MONITOR","station "+i+" failed to settle");
                    }
                    return;
                }
            }
            throw new Exception("Network did not settle");
        }

        internal void Confirm(int origin,string task,int sequence)
        {
            var e=nodes[origin];
            e.Expect(e.decision!=null && e.decision.StartsWith("REASSIGN|"+task+"|"+origin+"|") &&
                e.agent.Model.DecisionPending && e.agent.Model.LastReplyCount==4,
                "missing decision "+task+" from "+origin+" status="+e.agent.Result.Status);
            e.Expect(gate.reads==sequence && gate.writes==sequence-1 && gate.Reading,"one pending read");
            gate.CurrentValue="";
            gate.Send("READ_CNF");
            e.Expect(gate.writes==sequence && gate.Payload==e.decision && gate.Writing,
                "wrong backlog payload "+gate.Payload+" expected "+e.decision+" for "+task+" from "+origin);
            gate.Send("WRITE_CNF");
            e.Expect(!gate.Writing && gate.Result=="WRITE_CONFIRMED","write confirmation");
        }
    }

    static void CheckNetwork()
    {
        BusTrace.CheckSequence();
        CheckDispatchTiming();
        for (int first=1;first<=5;first++) for (int second=1;second<=5;second++)
        {
            var line=new Line();
            line.work[first]="WP001";
            line.Scan(6,Target);
            line.Scan(12,Target);
            line.Confirm(first,"WP002",1);
            int destination=int.Parse(line.gate.Payload.Split('|')[3]);
            line.localNext[destination]="WP002|1|100|16|"+destination;
            line.Scan(12.5,Following);
            line.nodes[first].Expect(line.nodes[first].agent.Model.LastResult=="TARGET_REMOVED" &&
                line.nodes[first].agent.Result.Status=="DELAY_HANDLED","first readback");
            line.localNext[destination]=null;
            // The first station remains delayed when another station takes over.
            line.work[second]="OTHER_JOB";
            line.Scan(17,Following);
            line.Scan(23,Following);
            line.Confirm(second,"WP003",2);
            line.Scan(23.5,Fourth);
            line.Scan(24,Fourth);
            line.nodes[second].Expect(line.nodes[second].agent.Model.LastResult=="TARGET_REMOVED" &&
                line.bus.requests==8 && line.bus.responses==8 && line.gate.writes==2 &&
                line.gate.reads==2,"rounds "+first+" then "+second+" must finish once each");
        }
        Console.WriteLine("Passed 25 first/second station pairs, 50 backlog writes, 200 routed replies, no reinitialization between faults.");

        for (int first=1;first<=5;first++) for (int second=1;second<=5;second++)
        {
            var retry=new Line();
            retry.work[first]="FIRST";
            for (int i=1;i<=5;i++) if (i!=first) retry.buffer[i]=3;
            retry.Scan(6,Following);
            retry.Scan(12,Following);
            retry.nodes[first].Expect(retry.nodes[first].agent.Model.LastResult=="PLAN_RETAINED" &&
                retry.gate.writes==0,"first round declined by all");
            for (int i=1;i<=5;i++) retry.buffer[i]=0;
            retry.Scan(13,Following);
            retry.nodes[first].Expect(retry.nodes[first].requests==1 &&
                retry.nodes[first].agent.Result.Status=="ALREADY_ATTEMPTED","no duplicate during one fault");
            retry.work[second]="SECOND";
            retry.Scan(17,Following); retry.Scan(23,Following);
            retry.Confirm(second,"WP003",1);
            if (first==1 && second==2)
                retry.nodes[2].Expect(retry.gate.Payload=="REASSIGN|WP003|2|4|66.4","WP003 commissioning case");
            retry.Scan(24,"NONE");
            retry.nodes[second].Expect(retry.nodes[second].agent.Model.LastResult=="TARGET_REMOVED" &&
                retry.bus.responses==8,"second origin readback");
        }
        Console.WriteLine("Passed 25 same-target WP003 cases after retention, including a new processing job at the same origin.");

        for (int first=1;first<=5;first++) for (int second=1;second<=5;second++)
        {
            if (first==second) continue;
            var overlap=new Line();
            overlap.work[first]="FIRST";
            overlap.Scan(6,Following);
            overlap.work[second]="SECOND";
            overlap.Scan(7,Following);
            for (int i=1;i<=5;i++) overlap.buffer[i]=3;
            overlap.Scan(12,Following);
            for (int i=1;i<=5;i++) overlap.buffer[i]=0;
            overlap.Scan(13,Following);
            overlap.Scan(22,Following);
            overlap.nodes[second].Expect(overlap.nodes[second].requests==0 &&
                overlap.nodes[second].agent.Result.Status=="PEER_NEGOTIATING","active peer deadline is inclusive");
            overlap.Scan(22.05,Following);
            overlap.Confirm(second,"WP003",1);
        }
        for (int a=1;a<=5;a++) for (int b=a+1;b<=5;b++)
        {
            var race=new Line();
            race.work[a]="A"; race.work[b]="B";
            race.Scan(6,Following); race.Scan(12,Following);
            race.Confirm(a,"WP003",1);
            race.nodes[b].Expect(race.nodes[b].decisions==0 && race.nodes[b].agent.Model.LastResult=="CONCURRENT_CALL",
                "crossed requests must have one winner");
        }
        // Station 5 publishes first. A numerical ID tie-break would incorrectly favor 1.
        var reversed=new Line();
        reversed.work[5]="FIRST"; reversed.work[1]="SECOND";
        reversed.Scan(6,Following);
        foreach (int i in new[]{5,1})
        {
            var n=reversed.nodes[i];
            n.SignalToEcc(n.agent.Sample(new Measurement {Station=i,Time=12,Type=1,
                Power=i==5?300:100,Processing=reversed.work[i],Remaining=60,Busy=true,
                Capacity=3,Quality=true,Tolerance=10,NextTask=Following}));
            n.Step(); n.Step();
        }
        reversed.nodes[5].Step(); reversed.nodes[1].Step();
        reversed.Scan(12,Following);
        reversed.Confirm(5,"WP003",1);
        reversed.nodes[1].Expect(reversed.nodes[1].decisions==0 && reversed.bus.requests==4,
            "first bus grant must win even for Station 5");
        Console.WriteLine("Passed 20 active claim/expiry cases and 10 simultaneous pairs with one backlog submission.");

        // WP002 arrives on Station 4 after WP003 has already been released.
        // Give the new origin its real 15-minute cycle. Compare an empty queue
        // (still fastest locally) with a loaded queue (offloading is faster).
        for (int loaded=0;loaded<=1;loaded++)
        {
            var route=new Line();
            route.work[1]="WP001";
            route.Scan(6,Target); route.Scan(12,Target);
            route.Confirm(1,"WP002",1);
            route.nodes[1].Expect(route.gate.Payload=="REASSIGN|WP002|1|4|51.4","first destination");
            route.localNext[4]="WP002|1|100|16|4";
            route.Scan(12.5,Following);
            route.localNext[4]=null;
            route.Scan(16,Following);
            route.Scan(31,Fourth);
            route.work[4]="WP002"; route.remaining[4]=15; route.buffer[4]=loaded*2;
            route.Scan(36.4,Fourth); route.Scan(37.9,Fourth);
            var e=route.nodes[4];
            e.Expect(e.requests==1 && e.agent.Model.LastReplyCount==4 && e.outgoing.TaskID=="WP004",
                "winning provider must skip released WP003 and negotiate WP004");
            if (loaded==0)
                e.Expect(e.agent.Model.LastResult=="PLAN_RETAINED" && route.gate.reads==1,"station 4 still fastest");
            else
            {
                route.Confirm(4,"WP004",2);
                e.Expect(route.gate.Payload=="REASSIGN|WP004|4|3|91.3","loaded station 4 should select station 3");
            }
        }
        Console.WriteLine("Passed Station 1 to 4 handoff, WP003 release, WP004 retention and WP004 award to Station 3.");

        var stale=new Line();
        stale.work[2]="DELAYED";
        stale.Scan(25,Following);
        stale.Scan(31,Following);
        stale.nodes[2].Expect(stale.nodes[2].agent.Result.Status=="TARGET_RELEASED" &&
            stale.bus.requests==0,"unchanged WP003 at release must be rejected");
        stale.Scan(31.05,Fourth);
        stale.Confirm(2,"WP004",1);

        var repeat=new Line();
        for (int round=0;round<10;round++)
        {
            int origin=round%5+1;
            int time=6+round*20;
            string task="TARGET"+round;
            string next=task+"|1|100|"+(time+10)+"|-1";
            repeat.work[origin]="ACTIVE"+round;
            repeat.Scan(time,next); repeat.Scan(time+6,next);
            repeat.Confirm(origin,task,round+1);
            repeat.Scan(time+7,"NONE");
            repeat.work[origin]=null;
            repeat.Scan(time+11,"NONE");
        }
        for (int i=1;i<=5;i++)
        {
            var e=repeat.nodes[i];
            e.Expect(e.requests==2 && e.decisions==2 && e.offers==8 && !e.CallActive &&
                !e.agent.Model.DecisionPending && !e.DeviationActive,"station "+i+" failed role rotation");
        }

        var parallel=new Line();
        parallel.work[2]="LEFT"; parallel.work[5]="RIGHT";
        parallel.localNext[2]="WP003|1|100|31|2";
        parallel.localNext[5]="WP004|1|100|46|5";
        parallel.Scan(6,"NONE"); parallel.Scan(12,"NONE");
        parallel.Confirm(2,"WP003",1);
        parallel.gate.Send("TICK");
        parallel.Confirm(5,"WP004",2);
        parallel.localNext[2]=parallel.localNext[5]=null;
        parallel.Scan(12.5,"NONE");
        parallel.nodes[5].Expect(parallel.gate.writes==2 && parallel.gate.reads==2 &&
            !parallel.nodes[2].agent.Model.DecisionPending && !parallel.nodes[5].agent.Model.DecisionPending,
            "independent simultaneous targets require exactly two serialized writes");
        Console.WriteLine("Passed ten consecutive faults on one network and two concurrent owned jobs through one dispatcher.");
    }

    // At 5 simulated min/s the two HMI command trips can take longer than
    // the old two-minute reply window. Use the actual station 2 measurements.
    static void CheckDispatchTiming()
    {
        var line=new Line();
        const string next="WP013|1|100|181|-1";
        line.work[2]="WP006";
        line.buffer[1]=line.buffer[2]=3;
        line.remaining[2]=40;
        line.Scan(87.55,"NONE");
        // WP004 was first seen on Station 1 later than WP006 on Station 2.
        // Starting both clocks at 87.55 would create a second, unintended overrun.
        line.work[1]="WP004"; line.remaining[1]=25.25; line.remaining[2]=29.4;
        var e=line.nodes[2];
        Action<double> tick=t=>e.SignalToEcc(e.agent.Sample(new Measurement {
            Station=2,Time=t,Processing="WP006",Busy=true,Remaining=29.4,Type=1,
            Power=150,Capacity=3,Buffer=3,Quality=true,Tolerance=10,NextTask=next}));
        tick(166.2); e.Step();
        tick(167.5); e.Step();
        e.Expect(e.commands.Peek()=="ISSUE_CFP","CFP prepared");
        for (int i=1;i<=5;i++)
        {
            if (i==2) continue;
            var peer=line.nodes[i];
            peer.SignalToEcc(peer.agent.Sample(new Measurement {Station=i,Time=169.1,
                Processing=line.work[i]??"",Busy=i==1,Remaining=i==1?25.25:0,
                Power=new[]{0,100,150,200,400,300}[i],Type=1,Buffer=line.buffer[i],
                Capacity=3,Quality=true,Tolerance=10,NextTask=next}));
            peer.Drain();
        }
        tick(169.1); e.Step();
        e.Expect(e.requests==1 && e.outgoing.IssuedMin==169.1 && e.outgoing.DeadlineMin>172.1,
            "delayed ISSUE_CFP must open a fresh reply window");
        tick(172.1);
        line.Scan(172.1,next);
        line.Confirm(2,"WP013",1);
        e.Expect(line.gate.Payload=="REASSIGN|WP013|2|4|216.4","station 2 must choose station 4");
        line.Scan(177.85,"WP014|1|100|196|-1");
        e.Expect(e.agent.Model.LastResult=="TARGET_REMOVED" && e.requests==1,"readback before release");
        Console.WriteLine("Station 2 issued after 2.9 min of HMI delay, accepted replies after 3 min and selected Station 4 for WP013.");

        var paused=new Line();
        paused.work[2]="WP006"; paused.remaining[2]=40;
        paused.Scan(87.55,"NONE");
        paused.work[1]="WP004"; paused.remaining[1]=25.25; paused.remaining[2]=29.4;
        paused.buffer[1]=paused.buffer[2]=3;
        paused.Scan(177.85,next);
        paused.Confirm(2,"WP013",1);
        var a=paused.nodes[2];
        a.Expect(a.outgoing.DeadlineMin==180 && Math.Abs(a.agent.Model.Delay-79.70)<0.0001 &&
            paused.gate.Payload=="REASSIGN|WP013|2|4|216.4","paused station 2 snapshot and deadline cap");
        paused.Scan(177.85,next);
        a.Expect(a.requests==1 && paused.gate.writes==1,"identical paused reading must not resubmit");
        Console.WriteLine("At 177.85 Station 2 showed 79.70 delay and submitted WP013 to Station 4 exactly once.");
    }
}
