using System;
using System.Collections.Generic;
using HMI.Main.Symbols.resource_agent;

// Verify.ps1 compiles the actual supervisor and dispatcher transitions and ST.
// Queue the service calls so external events can arrive between ECC actions.
partial class EccTrace
{
    readonly AgentFunctions agent = new AgentFunctions();
    readonly BacklogTrace backlog;
    readonly int station;
    readonly BusTrace bus;
    readonly Queue<string> commands = new Queue<string>();
    readonly List<string> trace = new List<string>();
    int decisions, offers, requests;
    bool outputOk = true;
    string decision;
    PeerData outgoing;

    void Expect(bool condition, string message)
    {
        if (!condition) throw new Exception(message+" at "+anomally_detectionState+
            " after "+string.Join(" ",trace));
    }

    void Emit(string name)
    {
        if (name!="STATUS_IND") commands.Enqueue(name);
    }

    void SignalToEcc(Signal signal)
    {
        switch (signal)
        {
            case Signal.None: return;
            case Signal.ResetDone: DeviationActive=HasProvider=CallActive=false; anomally_detectionStep("RESET_DONE"); return;
            case Signal.SampleReady: anomally_detectionStep("SAMPLE_READY"); return;
            case Signal.RequestReceived: anomally_detectionStep("REQUEST_RECEIVED"); return;
            case Signal.ReplyReceived: anomally_detectionStep("REPLY_RECEIVED"); return;
            case Signal.Violation: DeviationActive=agent.Model.Violation; anomally_detectionStep("VIOLATION"); return;
            case Signal.CallPrepared:
                CallActive=agent.Model.CallActive; HasProvider=agent.Model.HasProvider;
                anomally_detectionStep("CALL_PREPARED"); return;
            case Signal.CollectionComplete: CallActive=agent.Model.CallActive; anomally_detectionStep("COLLECTION_COMPLETE"); return;
            case Signal.ProviderSelected: HasProvider=agent.Model.HasProvider; anomally_detectionStep("PROVIDER_SELECTED"); return;
            case Signal.ProposalPrepared: anomally_detectionStep("PROPOSAL_PREPARED"); return;
            case Signal.NoImprovement: HasProvider=agent.Model.HasProvider; anomally_detectionStep("NO_IMPROVEMENT"); return;
            case Signal.SendRequest: ++requests; outgoing=agent.Result.Tx; break;
            case Signal.SendProposal: ++offers; outgoing=agent.Result.Tx; break;
            case Signal.Decision:
                if (!outputOk) break;
                ++decisions;
                decision=agent.Result.Decision;
                backlog.Submit(station,decision);
                break;
            case Signal.Observed: case Signal.WaitForReply:
            case Signal.CallCancelled: case Signal.Finished: break;
            default: throw new Exception("unknown result");
        }
        if (bus!=null && outputOk && (signal==Signal.SendRequest || signal==Signal.SendProposal))
            bus.Send(station,outgoing);
        Signal outcome=agent.Outcome(signal,outputOk);
        CallActive=agent.Model.CallActive;
        DeviationActive=agent.Model.Violation;
        HasProvider=agent.Model.HasProvider;
        switch (outcome)
        {
            case Signal.Observed: anomally_detectionStep("OBSERVED"); break;
            case Signal.WaitForReply: anomally_detectionStep("WAIT_FOR_REPLY"); break;
            case Signal.CallCancelled: anomally_detectionStep("CALL_CANCELLED"); break;
            case Signal.Finished: anomally_detectionStep("FINISHED"); break;
            default: throw new Exception("Unhandled ECC outcome "+outcome);
        }
    }

    void Step()
    {
        string cmd=commands.Dequeue();
        trace.Add(cmd);
        switch (cmd)
        {
            case "RESET_AGENT": SignalToEcc(agent.Reset()); break;
            case "READY": SignalToEcc(agent.Ready()); break;
            case "OBSERVE": SignalToEcc(agent.Observe()); break;
            case "INITIATE_CALL": SignalToEcc(agent.InitiateCall()); break;
            case "ISSUE_CFP": SignalToEcc(agent.IssueCfp()); break;
            case "PROCESS_REPLY": SignalToEcc(agent.ProcessReply()); break;
            case "SELECT_PROVIDER": SignalToEcc(agent.SelectProvider()); break;
            case "REASSIGN": SignalToEcc(agent.Reassign()); break;
            case "RETAIN_PLAN": SignalToEcc(agent.RetainPlan()); break;
            case "INTERPRET_REQUEST": SignalToEcc(agent.InterpretRequest()); break;
            case "SUBMIT_PROPOSAL": SignalToEcc(agent.SubmitProposal()); break;
            default: throw new Exception(cmd);
        }
    }

    void Drain()
    {
        for(int i=0;commands.Count!=0 && i<120;i++) Step();
        Expect(commands.Count==0 && !Busy && anomally_detectionState==(agent.Model.CallActive?"WAIT_REPLIES":"MONITOR"),"ECC did not settle");
    }

    void Sample(double t, string task="WP002|1|100|16|1", double remaining=60, bool quality=true, int buffer=0)
    {
        SignalToEcc(agent.Sample(new Measurement { Station=1, Time=t, Processing="WP001",
            Busy=true, Remaining=remaining, Type=1, Power=100, Capacity=3, Buffer=buffer,
            Quality=quality, Tolerance=10, NextTask=task }));
    }

    void Ask(int id)
    {
        SignalToEcc(agent.Receive(new PeerData {Kind=PeerData.Request,OriginID=id,
            TaskID="CALL"+id,WorkpieceType=1,EnergyWh=75,ReleaseMin=22,
            IssuedMin=agent.Model.CallActive?12:6,DeadlineMin=14}));
    }

    void Bid(int id)
    {
        SignalToEcc(agent.Receive(new PeerData {Kind=PeerData.Proposal,OriginID=1,
            ProviderID=id,TaskID="WP002",IssuedMin=12,Available=id!=2,FinishMin=id==4?51.4:81}));
    }

    EccTrace(int id, BacklogTrace shared, BusTrace network)
    {
        station=id; backlog=shared; bus=network;
        anomally_detectionStep("INIT");
        Step();
    }

    EccTrace() : this(1,new BacklogTrace(),null)
    {
        Sample(6);
        Drain();
        Expect(string.Join(" ",trace)=="RESET_AGENT READY OBSERVE READY","initialization");
        for (int i=0;i<100;i++) Sample(6);
        Drain();
        Expect(trace.Count==4 && AgentState==10,"global pause");
    }

    static EccTrace Delayed()
    {
        var e=new EccTrace();
        e.Sample(12); e.Drain();
        e.Expect(e.requests==1 && e.AgentState==50 && e.CallActive &&
            e.outgoing.DeadlineMin==15 && e.outgoing.EnergyWh==100 &&
            string.Join(" ",e.trace).EndsWith("OBSERVE INITIATE_CALL ISSUE_CFP READY"),"capability request");
        return e;
    }

    const string Target="WP002|1|100|16|-1", Following="WP003|1|100|31|-1";

    static EccTrace Screenshot(bool reply)
    {
        var e=new EccTrace();
        e.anomally_detectionStep("INIT"); e.Drain();
        e.Sample(6.30,Target); e.Drain();
        e.Sample(13.50,Target,59.15); e.Drain();
        e.Expect(e.DeviationActive && e.CallActive && !e.HasProvider &&
            e.outgoing.DeadlineMin==15 && e.outgoing.IssuedMin==13.5,"reserve before release");
        if (reply) e.StationFive();
        return e;
    }

    void StationFive()
    {
        SignalToEcc(agent.Receive(new PeerData {Kind=PeerData.Proposal,OriginID=1,
            TaskID="WP002",IssuedMin=13.50,ProviderID=5,Available=true,FinishMin=61.50}));
        Drain();
    }

    void Decline(int provider)
    {
        SignalToEcc(agent.Receive(new PeerData {Kind=PeerData.Proposal,OriginID=1,
            TaskID="WP002",IssuedMin=13.50,ProviderID=provider,Available=false}));
    }

    void CompleteScreenshot()
    {
        Decline(2); Decline(3); Decline(4);
        Sample(15,Target,59.15);
        Drain();
    }

    void Offer(int provider)
    {
        var finishes=new double[]{0,0,66.2,61.3,51.4,61.5};
        SignalToEcc(agent.Receive(new PeerData {Kind=PeerData.Proposal,OriginID=1,
            TaskID="WP002",IssuedMin=12,ProviderID=provider,Available=true,FinishMin=finishes[provider]}));
    }

    static void CheckCollection()
    {
        int orders=0;
        var peers=new[]{2,3,4,5};
        foreach (int a in peers) foreach (int b in peers) foreach (int c in peers)
        {
            if (a==b || b==c || a==c) continue;
            int d=14-a-b-c;
            var burst=Delayed();
            burst.Sample(14.95); burst.Drain();
            burst.Offer(a); burst.Offer(b); burst.Offer(c); burst.Offer(d);
            burst.Expect(burst.agent.Queued==3 && burst.agent.RepliesPending,"three offers queued");
            burst.Sample(15.05);
            burst.Step();
            burst.Expect(burst.agent.Model.ReplyCount==1 && burst.agent.Queued==3 &&
                burst.anomally_detectionState=="WAIT_REPLIES","one reply per command");
            burst.Drain();
            burst.Expect(burst.trace.FindAll(x=>x=="PROCESS_REPLY").Count==4,"four distinct reply steps");
            burst.Expect(burst.decisions==1 && burst.decision=="REASSIGN|WP002|1|4|51.4" &&
                burst.agent.Model.LastReplyCount==4 && burst.agent.Model.AllRepliesReceived &&
                !burst.agent.RepliesPending && burst.backlog.reads==1,"fastest of four queued proposals");
            orders++;
        }
        var e=Delayed();
        e.Expect(orders==24,"all proposal orders");
        e.Offer(2); e.Offer(3); e.Offer(5); e.Offer(2);
        e.Sample(15.01); e.Offer(4); e.Drain();
        e.Expect(e.decisions==0 && e.backlog.reads==0 && e.agent.Model.LastReplyCount==3 &&
            e.agent.Model.LastResult=="INCOMPLETE_REPLIES" && e.agent.Model.DeadlineReached &&
            !e.agent.Model.AllRepliesReceived && e.trace.Contains("RETAIN_PLAN"),
            "duplicate and late fourth reply cannot authorize assignment");
        e.Sample(16,Following); e.Drain();
        e.Expect(e.requests==2 && !e.agent.Model.DeadlineReached && !e.agent.Model.AllRepliesReceived &&
            e.agent.Model.ReplyCount==0 && e.agent.Model.LastReplyCount==3,"new round resets collection flags");

        e=Delayed();
        e.Offer(2); e.Offer(3); e.Offer(5); e.Sample(15); e.Offer(4); e.Drain();
        e.Expect(e.decision=="REASSIGN|WP002|1|4|51.4","reply queued at exact deadline");
        e=Delayed();
        e.Offer(2); e.Offer(3); e.Offer(5); e.Offer(4); e.Sample(16); e.Drain();
        e.Expect(e.decisions==0 && !e.agent.Model.DecisionPending,"release wins over queued offers");
        e=Delayed();
        e.Offer(4); e.Offer(5); e.Offer(2); e.Offer(3); e.Drain();
        e.Expect(e.agent.Model.AllRepliesReceived && !e.agent.Model.DeadlineReached &&
            e.decision=="REASSIGN|WP002|1|4|51.4","four peers close early");
        Console.WriteLine("All 24 queued bid orders selected Station 4. Late, duplicate, missing and released cases passed.");
    }

    static void CheckRecovery()
    {
        var missed=new EccTrace();
        missed.outputOk=false;
        missed.Sample(12); missed.Drain();
        missed.Expect(!missed.CallActive && missed.agent.Model.LastResult=="OUTPUT_FAILED","unsent CFP");
        missed.outputOk=true;
        missed.Sample(12.1); missed.Drain();
        missed.Expect(missed.CallActive && missed.outgoing.IssuedMin==12.1,"an unsent CFP must not consume the task");
        missed=new EccTrace();
        missed.Sample(12); missed.Step(); missed.Step();
        missed.Sample(15); missed.Drain();
        missed.Expect(missed.requests==0 && !missed.CallActive && missed.agent.Result.Status=="TOO_LATE",
            "no CFP inside release reserve");
        missed.Sample(16,Following); missed.Drain();
        missed.Expect(missed.requests==1 && missed.outgoing.TaskID=="WP003","new target after missed dispatch");

        var e=Screenshot(true);
        e.CompleteScreenshot();
        e.Expect(e.decision=="REASSIGN|WP002|1|5|61.5" && e.HasProvider &&
            e.agent.Model.DecisionPending && !e.CallActive && e.agent.Model.ReplyCount==4,"published, awaiting removal");
        e.Sample(15.1,Target,59.15); e.Drain();
        e.Sample(15.2,"broken",59.15); e.Drain();
        e.Sample(15.3,Following,59.15,false); e.Drain();
        e.Expect(e.agent.Model.DecisionPending && e.requests==1,"no evidence from malformed or bad reads");
        e.Sample(15.4,Following,59.15); e.Drain();
        e.Sample(20.35,Following,59.15); e.Drain();
        e.Expect(e.requests==1 && e.agent.Model.LastResult=="TARGET_REMOVED" &&
            !e.agent.Model.DecisionPending && e.agent.Model.LastReplyCount==4 &&
            Math.Abs(e.agent.Model.Delay-13.2)<0.0001,"observed removal suppresses further awards");
        e.anomally_detectionStep("INIT"); e.Drain();
        e.Expect(!e.HasProvider && !e.DeviationActive && e.agent.Model.LastResult=="" &&
            e.agent.Model.ReplyCount==0,"reset diagnostics");

        e=Screenshot(true);
        e.CompleteScreenshot();
        e.Sample(16,Following,59.15); e.Drain();
        e.Expect(e.requests==2 && e.outgoing.TaskID=="WP003" && !e.HasProvider &&
            e.agent.Model.LastResult=="UNCONFIRMED" && e.agent.Model.LastReplyCount==4 &&
            e.agent.Model.ReplyCount==0,"natural release cannot confirm a write");
        e.StationFive();
        e.Expect(e.agent.Model.ReplyCount==0,"late proposal cannot affect WP003");

        e=Screenshot(true);
        e.Sample(20.35,Following,59.15); e.Drain();
        e.Expect(e.requests==2 && e.CallActive && e.decisions==0 && e.outgoing.TaskID=="WP003" &&
            e.agent.Model.LastResult=="STALE_TASK" && e.agent.Model.LastReplyCount==1,"coalesced release retries immediately");

        e=Screenshot(false);
        e.Sample(15,Target,59.15); e.Drain();
        e.StationFive();
        e.Sample(15.3,Target,59.15); e.Drain();
        e.Expect(e.requests==1 && e.decisions==0 && !e.HasProvider &&
            e.agent.Model.LastResult=="INCOMPLETE_REPLIES","no duplicate on overdue reply");
        e.Sample(16,Following,59.15); e.Drain();
        e.Expect(e.requests==2 && e.outgoing.TaskID=="WP003","new task after no offers");

        e=Screenshot(true);
        e.Decline(2); e.Decline(3); e.Drain();
        e.Decline(4); e.Step(); e.Step();
        e.Expect(e.commands.Peek()=="REASSIGN","final proposal triggers selection");
        e.Sample(16.1,Following,59.15); e.Drain();
        e.Expect(e.requests==2 && e.decisions==0 && e.agent.Model.LastResult=="STALE_TASK",
            "release between selection and publication");
        e=Screenshot(true);
        e.outputOk=false;
        e.CompleteScreenshot();
        e.outputOk=true;
        e.Sample(15.2,Target,59.15); e.Drain();
        e.Expect(!e.agent.Model.DecisionPending && e.decisions==0 && e.requests==1 &&
            e.agent.Model.LastResult=="OUTPUT_FAILED","failed event is not a successful reassignment");
        e.Sample(16,Following,59.15); e.Drain();
        e.Expect(e.requests==2 && e.outgoing.TaskID=="WP003","retry after output failure");

        e=new EccTrace();
        e.Sample(15,Target); e.Drain();
        e.Expect(e.requests==0 && e.agent.Result.Status=="TOO_LATE","no time for a positive reply window");
        e.Sample(16,Following); e.Drain();
        e.Expect(e.requests==1 && e.outgoing.TaskID=="WP003","first feasible target");
        Console.WriteLine("WP002 replay passed: reserve, retained counts, pending write, readback, stale and failed rounds, WP003 recovery.");
    }

    internal static void Run()
    {
        CheckCollection();
        CheckRecovery();
        CheckNetwork();
        var e=new EccTrace();
        e.Sample(6,buffer:1); e.Sample(6,buffer:2); e.Drain();
        e.Expect(e.trace.Count==6,"same-minute changes coalesce");
        e.Sample(6,quality:false); e.Drain();
        e.Expect(e.agent.Result.Status=="INVALID_SAMPLE","quality");
        e.Sample(6); e.Drain();
        e.Ask(2); e.Drain();
        e.Expect(e.offers==1 && e.outgoing.Available && e.outgoing.TaskID=="CALL2","idle responder");
        e.Sample(12,"WP002|1|100|16|"); e.Drain();
        e.Expect(e.agent.Result.Status=="INVALID_NEXT_TASK" && e.requests==0,"truncated task");
        e=Delayed();
        e.Bid(2); e.Bid(2); e.Ask(3); e.Bid(4); e.Bid(5);
        e.Expect(e.agent.Queued==4,"hold messages while processing");
        e.Drain();
        e.Expect(e.offers==1 && e.outgoing.OriginID==3 && !e.outgoing.Available &&
            e.agent.Model.ReplyCount==3 && e.AgentState==50 && !e.trace.Contains("SELECT_PROVIDER"),
            "crossed call, duplicate and negative reply");
        e.Bid(3); e.Drain();
        e.Expect(e.decisions==1 && e.decision=="REASSIGN|WP002|1|4|51.4" &&
            string.Join(" ",e.trace).EndsWith("PROCESS_REPLY SELECT_PROVIDER REASSIGN READY"),"award");
        e.Expect(e.backlog.reads==1 && e.backlog.writes==0,"immediate read");
        e.backlog.CurrentValue="previous"; e.backlog.Send("READ_CNF");
        e.Expect(e.backlog.Result=="BACKLOG_BUSY" && e.backlog.writes==0,"busy backlog");
        e.backlog.CurrentValue=""; e.backlog.Send("TICK"); e.backlog.Send("READ_CNF");
        e.Expect(e.backlog.writes==1 && e.backlog.Payload==e.decision,"retry decision");
        e.backlog.Send("WRITE_CNF"); e.backlog.Send("TICK");
        e.Expect(e.backlog.Result=="WRITE_CONFIRMED" && e.backlog.reads==2,"no duplicate");
        e.Sample(13); e.Drain();
        e.Expect(e.requests==1 && e.decisions==1,"one round per job");
        e=Delayed();
        e.Sample(13); e.Drain();
        e.Expect(!e.trace.Contains("SELECT_PROVIDER"),"no premature selection");
        e.Sample(15); e.Drain();
        e.Expect(e.decisions==0 && e.agent.Model.LastResult=="INCOMPLETE_REPLIES" &&
            e.trace.Contains("RETAIN_PLAN"),"no offers");
        e=Delayed(); e.Bid(4); e.Drain(); e.Sample(15); e.Drain();
        e.Expect(e.decisions==0 && e.agent.Model.LastReplyCount==1 &&
            e.agent.Model.LastResult=="INCOMPLETE_REPLIES","no award on one offer");
        e=Delayed(); e.Sample(12,"NONE"); e.Drain();
        e.Expect(!e.CallActive && !e.trace.Contains("SELECT_PROVIDER"),"withdrawal");
        e=Delayed(); e.Sample(12,remaining:54); e.Drain();
        e.Expect(!e.CallActive && !e.trace.Contains("SELECT_PROVIDER"),"recovery");
        e=Delayed(); e.Bid(4); e.Bid(2); e.Bid(3); e.Drain(); e.Bid(5); e.Step(); e.Step();
        e.Expect(e.commands.Peek()=="REASSIGN","reassignment outstanding");
        e.Sample(16); e.Drain();
        e.Expect(e.decisions==0,"release during selection");
        e=Delayed(); e.Sample(0); e.Drain();
        e.Expect(!e.CallActive && e.AgentState==10,"clock reset");
        e=new EccTrace();
        for(int i=0;i<18;i++) e.Ask(2);
        e.Expect(e.agent.QueueOverflow && e.agent.Queued==16,"overflow latched");
        e.Drain();
        e.Expect(e.offers==17 && e.agent.Queued==0,"FIFO capacity");
        e.anomally_detectionStep("INIT"); e.Drain();
        e.Expect(!e.agent.QueueOverflow,"reset overflow");
        var d=new BacklogTrace();
        d.TimeMin=12; d.StationError=1; d.Send("TICK");
        d.Decision2="second"; d.Send("SUBMIT2");
        e.Expect(d.reads==0,"bad clock measurement prevents write");
        d.StationError=0; d.Send("TICK");
        d.ReadError=1; d.Send("READ_CNF");
        e.Expect(d.Result=="READ_ERROR" && d.writes==0,"read error preserves queue");
        d.ReadError=0; d.Send("TICK"); d.Send("READ_CNF");
        d.Decision5="fifth"; d.Send("SUBMIT5");
        e.Expect(d.Payload=="second" && d.reads==2 && d.writes==1,"one write in flight");
        d.WriteError=1; d.Send("WRITE_CNF");
        e.Expect(d.Result=="WRITE_ERROR","report failed write");
        d.TimeMin=13; d.Send("TICK"); d.Send("READ_CNF");
        e.Expect(d.Payload=="fifth" && d.writes==2,"next origin after write error");
        d.WriteError=0; d.Send("WRITE_CNF");
        d.Decision3="third"; d.Send("SUBMIT3"); d.CurrentValue="occupied"; d.Send("READ_CNF");
        d.TimeMin=0; d.Send("TICK");
        e.Expect(d.Pending3=="" && d.Result=="RESET","clear queue on time reset");
        Console.WriteLine("ECC source replay passed: pause, coalescing, peer FIFO, negotiation, deadline, stale task, reset, backlog write and retry.");
    }
}
partial class BacklogTrace
{
    internal int reads, writes;
    internal BacklogTrace() { Send("INIT"); }
    internal void Send(string name) { BacklogDispatchStep(name); }
    internal void Submit(int station, string value)
    {
        GetType().GetField("Decision"+station).SetValue(this,value);
        Send("SUBMIT"+station);
    }
    void Emit(string name)
    {
        if (name=="READ_REQ") ++reads;
        if (name=="WRITE_REQ") ++writes;
    }
}
