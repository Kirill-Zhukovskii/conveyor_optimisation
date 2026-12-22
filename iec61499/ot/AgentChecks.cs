using System;
using HMI.Main.Symbols.resource_agent;

static class AgentChecks
{
    static int checks;
    static void Check(bool success, string name)
    {
        if (!success) throw new Exception(name);
        ++checks;
    }

    static Measurement Sample(int id, double time, bool delayed, string task = "WP002|1|100|16|-1")
    {
        return new Measurement {
            Station = id, Time = time, Type = 1, Power = new[] {0, 100, 150, 200, 400, 300}[id],
            Processing = delayed ? "WP001" : "", Remaining = delayed ? 60 : 0,
            Busy = delayed, Buffer = 0, Capacity = 3,
            Tolerance = 10, Quality = true, NextTask = task
        };
    }

    static Evaluation Scan(StationAgent a, Measurement s)
    {
        a.ObserveSystem(s);
        var r = new Evaluation();
        a.EvaluateBehaviour(r);
        if (r.Initiate)
        {
            a.IssueCall(r);
            if (!a.StartCollection(r.Tx,s.Time)) throw new Exception("CFP failed");
            a.RequestSent();
        }
        else if (a.SelectionDue) a.SelectProvider(r);
        return r;
    }

    static Evaluation Receive(StationAgent a, PeerData data)
    {
        var r = new Evaluation();
        a.Receive(data, r);
        return r;
    }

    static PeerData Bid(int station, double finish)
    {
        return new PeerData {Kind=PeerData.Proposal, OriginID=1, ProviderID=station,
            TaskID="WP002", IssuedMin=12, Available=true, FinishMin=finish};
    }

    static void Refuse(StationAgent a, params int[] providers)
    {
        foreach (int id in providers)
        {
            var p=Bid(id,0);
            p.Available=false;
            Check(Receive(a,p).Status=="REPLY_RECORDED","distinct refusal");
        }
    }

    static StationAgent Open(out PeerData request, string task = "WP002|1|100|16|-1")
    {
        var a = new StationAgent();
        Scan(a, Sample(1, 6, true, task));
        Check(Scan(a, Sample(1, 11.9, true, task)).Tx.Kind == 0, "no early call");
        request = Scan(a, Sample(1, 12, true, task)).Tx;
        Check(a.Delay == 6 && a.Start == 6 && a.Expected == 66 && a.Violation, "latched model");
        Check(request.Kind == PeerData.Request && request.OriginID == 1 &&
              request.DeadlineMin == 15 && request.IssuedMin == 12, "request window");
        return a;
    }

    public static int Main()
    {
        try { RunChecks(); return 0; }
        catch (Exception ex) { Console.Error.WriteLine(ex); return 1; }
    }

    static void RunChecks()
    {
        foreach (var name in new[] {"StationID", "SystemType", "BufferCount", "BufferCapacity", "ReadError"})
            Check(typeof(SAMPLEEventArgs).GetProperty(name).PropertyType == typeof(int?), name + " requires DINT");
        foreach (var name in new[] {"TimeMin", "PowerW", "RemainingMin", "TolerancePct"})
            Check(typeof(SAMPLEEventArgs).GetProperty(name).PropertyType == typeof(double?), name + " requires LREAL");
        Check(typeof(SAMPLEEventArgs).GetProperty("ProductionPaused") == null, "no fault injection input");
        Check(typeof(SAMPLEEventArgs).GetProperty("Command") == null, "independent sample event");
        Check(typeof(RECEIVE_CALLEventArgs).GetProperty("RxOriginID").PropertyType == typeof(int?), "request origin");
        Check(typeof(RECEIVE_REPLYEventArgs).GetProperty("RxProviderID").PropertyType == typeof(int?), "reply provider");
        Check(typeof(RECEIVE_CALLEventArgs).GetProperty("RxEnergyWh").PropertyType == typeof(double?), "request energy");
        Check(typeof(RECEIVE_REPLYEventArgs).GetProperty("RxFinishMin").PropertyType == typeof(double?), "reply finish");
        foreach (var method in new[] {"FireEvent_STATUS_UPDATE","FireEvent_REQUEST_CAPABILITY","FireEvent_SUBMIT_OFFER"})
            foreach (var output in typeof(sDefault).GetMethod(method).GetParameters())
                if (output.Name.EndsWith("Min") || output.Name == "TxEnergyWh")
                    Check(output.ParameterType == typeof(double), output.Name + " requires LREAL");

        // Test the same code in all five originator roles and all twenty peer paths.
        for (int origin=1; origin<=5; origin++)
        {
            var a = new StationAgent();
            var m = Sample(origin, 6, true);
            m.Remaining = Math.Ceiling(6000/m.Power);
            Scan(a, m);
            m = Sample(origin, 12, true);
            m.Remaining = Math.Ceiling(6000/m.Power);
            var call = Scan(a, m).Tx;
            Check(call.Kind == PeerData.Request && call.OriginID == origin && call.TaskID == "WP002", "symmetric originator");
            for (int peer=1; peer<=5; peer++)
            {
                if (peer == origin) continue;
                var b = new StationAgent();
                Scan(b, Sample(peer, 12, false));
                var proposal = Receive(b, call).Tx;
                Check(proposal.Kind == PeerData.Proposal && proposal.Available &&
                      proposal.ProviderID == peer && proposal.OriginID == origin, "symmetric participant");
                Check(Receive(a,proposal).Status=="REPLY_RECORDED","accept typed offer");
                Check(Receive(a,proposal).Status!="REPLY_RECORDED","ignore duplicate");
            }
            var result = Scan(a, m);
            if (origin == 4)
                Check(result.Status == "PLAN_RETAINED" && result.Decision == "", "station 4 remains fastest");
            else
                Check(result.Decision == "REASSIGN|WP002|" + origin + "|4|51.4", "allocation");
            Check(Scan(a,m).Tx.Kind == 0, "one negotiation per delayed piece");
            Console.WriteLine("Station " + origin + " " + result.Status + " " + result.Decision);
        }

        PeerData request;
        var agent = Open(out request, "WP002|1|100|16|1");
        var idle = new StationAgent();
        Scan(idle, Sample(4,12,false));
        var offer = Receive(idle,request).Tx;
        Check(request.DelayedID=="WP001" && request.TaskID=="WP002","active and future IDs");
        Check(offer.FreeSlots==3 && offer.PowerW==400 && offer.ServiceMin==15,"offer capacity fields");
        Check(offer.FinishMin==51.4 && offer.Available, "100 Wh finish");
        var changed = Open(out request, "WP002|1|200|16|1");
        Check(request.EnergyWh == 200 && request.WorkpieceType == 1,"energy independent of type");
        var highEnergy = Receive(idle,request).Tx;
        Check(highEnergy.FinishMin==66.4, "200 Wh finish");
        Receive(changed,highEnergy);
        Refuse(changed,2,3,5);
        Check(Scan(changed,Sample(1,14,true,"WP002|1|200|16|1")).Decision ==
              "REASSIGN|WP002|1|4|66.4", "energy survives the full exchange");
        var machine = new StationAgent();
        Scan(machine,Sample(1,6,false,"WP002|1|200|16|1"));
        var active = Sample(1,24,true);
        active.Processing = "WP002";
        active.Remaining = 120;
        Scan(machine, active);
        Check(machine.Start == 24 && machine.Expected == 144, "live energy overrides baseline recipe");
        active = Sample(1,30,true);
        active.Processing = "WP002";
        active.Remaining = 120;
        Scan(machine, active);
        Check(!machine.Violation && machine.Delay==6, "200 Wh job has twelve minutes tolerance");
        var longId = new string('A',31)+"Z";
        Open(out request, longId+"|1|75.5|16");
        Check(request.TaskID == longId && request.EnergyWh == 75.5,"compact payload and full ID");
        Check(Receive(idle,request).Tx.TaskID==longId,"typed ID round trip");

        agent = Open(out request);
        var loading = Sample(2,12,false);
        loading.Buffer = 3;
        Scan(idle,loading);
        var refusal = Receive(idle,request);
        Check(refusal.Status=="BUFFER_FULL" && !refusal.Tx.Available && refusal.Tx.Kind==2,"full buffer");
        Check(Receive(agent,refusal.Tx).Status=="REPLY_RECORDED","count refusal");
        loading = Sample(2,12,false);
        loading.Type = 2;
        Scan(idle,loading);
        Check(Receive(idle,request).Status=="INCOMPATIBLE", "type refusal");
        Check(Receive(agent,request).Tx.Kind==0,"ignore own broadcast");
        var wrong = Bid(3,60); wrong.OriginID=2;
        Check(Receive(agent,wrong).Status!="REPLY_RECORDED","wrong origin");
        wrong=Bid(3,60); wrong.TaskID="WP008";
        Check(Receive(agent,wrong).Status!="REPLY_RECORDED","wrong task");
        wrong=Bid(3,60); wrong.IssuedMin=10;
        Check(Receive(agent,wrong).Status!="REPLY_RECORDED","stale reply");
        Check(Scan(agent,Sample(1,13,true)).Status=="COLLECTING","wait for remaining peers");
        Check(Scan(agent,Sample(1,15,true)).Status=="INCOMPLETE_REPLIES","timeout");
        agent = Open(out request);
        foreach (int i in new [] { 4, 3 }) Receive(agent,Bid(i,75));
        Refuse(agent,2,5);
        Check(Scan(agent,Sample(1,14,true)).Decision=="REASSIGN|WP002|1|3|75","tie break");
        agent = Open(out request);
        Receive(agent,Bid(3,150));
        Refuse(agent,2,4,5);
        Check(Scan(agent,Sample(1,14,true)).Status=="PLAN_RETAINED","preserve faster plan");
        agent = Open(out request);
        Receive(agent,Bid(3,65));
        Check(Scan(agent,Sample(1,16,true)).Status=="STALE_TASK","released workpiece locked");
        agent = Open(out request);
        Check(Scan(agent,Sample(1,14,true,"WP002|1|150|16|-1")).Status=="STALE_TASK","energy changed");
        agent = Open(out request);
        var other = new StationAgent();
        Scan(other,Sample(2,6,true));
        Scan(other,Sample(2,12,true));
        // The bus admits the first origin, so only its request reaches the competing caller.
        Check(Receive(other,request).Status=="CONCURRENT_CALL","queued origin yields");
        Check(Scan(other,Sample(2,14,true)).Decision=="","no second award");
        Receive(agent,Bid(4,51.4));
        Refuse(agent,2,3,5);
        Check(Scan(agent,Sample(1,14,true)).Decision.EndsWith("|4|51.4"),"first origin remains active");
        agent = Open(out request);
        Check(Scan(agent,Sample(1,14,true,"WP002|1|100|16|4")).Status=="STALE_TASK","changed owner");
        Scan(agent,Sample(1,0,false));
        Check(!agent.Violation && agent.Delay==0,"reset");
        Scan(agent,Sample(1,6,true,"NONE"));
        Check(Scan(agent,Sample(1,12,true,"NONE")).Status=="NO_FUTURE_TASK","no candidate");
        Check(Scan(agent,Sample(1,12,true,"WP002|1|100|16|2")).Status=="FOREIGN_OWNER","foreign owner");
        Check(Scan(agent,Sample(1,12,true,"WP002|2|100|16|-1")).Status=="TYPE_MISMATCH","incompatible target");
        Check(Scan(agent,Sample(1,12,true,"WP001|1|100|16|-1")).Status=="ALREADY_PROCESSING","committed job");
        Check(Scan(agent,Sample(1,12,true)).Tx.TaskID=="WP002","fresh task after NONE without resetting");
        var bad = Sample(1,13,true);
        bad.Quality=false;
        Check(Scan(agent,bad).Status=="INVALID_SAMPLE","quality");
        Console.WriteLine(checks+" assertions passed");
        EccTrace.Run();
    }
}
