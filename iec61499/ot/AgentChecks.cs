using System;
using HMI.Main.Symbols.Agent_1;

static class AgentChecks
{
    static int checks;
    static void Check(bool success, string name)
    {
        if (!success) throw new Exception(name);
        ++checks;
    }

    static Measurement Sample(int id, double time, bool delayed, string task = "")
    {
        return new Measurement {
            Station = id, Time = time, Type = 1, Power = new[] {0, 100, 150, 200, 400, 300}[id],
            Processing = delayed ? "WP001" : "", Remaining = delayed ? 60 : 0,
            Busy = delayed, Paused = delayed, Buffer = 0, Capacity = 3,
            Tolerance = 10, Quality = true, NextTask = task
        };
    }

    static Evaluation Scan(StationAgent a, Measurement s)
    {
        a.ObserveSystem(s);
        var r = new Evaluation();
        a.EvaluateBehaviour(r);
        if (r.Initiate) a.IssueCall(r);
        else a.SelectProvider(r);
        return r;
    }

    static Evaluation Receive(StationAgent a, int sender, string text)
    {
        var r = new Evaluation();
        a.Receive(sender, text, r);
        return r;
    }

    static StationAgent Open(out string cfp)
    {
        var a = new StationAgent();
        Scan(a, Sample(1, 6, true));
        Check(Scan(a, Sample(1, 11.9, true)).Tx == "", "no early call");
        cfp = Scan(a, Sample(1, 12, true)).Tx;
        Check(a.Delay == 6 && a.Start == 6 && a.Expected == 66, "latched model");
        Check(cfp.StartsWith("CFP|") && cfp.Contains("|WP002|"), "next eligible task");
        return a;
    }

    public static int Main()
    {
        try { RunChecks(); return 0; }
        catch (Exception ex) { Console.Error.WriteLine(ex); return 1; }
    }

    static void RunChecks()
    {
        foreach (var name in new[] {"Command", "StationID", "SystemType", "BufferCount", "BufferCapacity", "ReadError", "PeerID"})
            Check(typeof(REQEventArgs).GetProperty(name).PropertyType == typeof(int?), name + " requires DINT");
        foreach (var name in new[] {"TimeMin", "PowerW", "RemainingMin", "TolerancePct"})
            Check(typeof(REQEventArgs).GetProperty(name).PropertyType == typeof(double?), name + " requires LREAL");
        var outputs = typeof(sDefault).GetMethod("FireEvent_CNF").GetParameters();
        Check(outputs[0].ParameterType == typeof(int), "CompletedOp requires DINT");
        for (int i = 6; i <= 8; ++i)
            Check(outputs[i].ParameterType == typeof(double), outputs[i].Name + " requires LREAL");

        // Every instance is tested as initiator and as each other station's peer.
        for (int origin=1; origin<=5; origin++)
        {
            var a = new StationAgent();
            var m = Sample(origin, 6, true);
            m.Remaining = Math.Ceiling(6000/m.Power);
            Scan(a, m);
            m = Sample(origin, 12, true);
            m.Remaining = Math.Ceiling(6000/m.Power);
            var call = Scan(a, m).Tx;
            Check(call.StartsWith("CFP|"), "symmetric originator");
            for (int peer=1; peer<=5; peer++)
            {
                if (peer == origin) continue;
                var b = new StationAgent();
                Scan(b, Sample(peer, 12, false));
                var proposal = Receive(b, origin, call).Tx;
                Check(proposal.StartsWith("PROPOSE|"), "symmetric participant");
                Receive(a, peer, proposal);
                Receive(a, peer, proposal);
            }
            var result = Scan(a, m);
            if (origin == 4)
            {
                Check(result.Status == "PLAN_RETAINED" && result.Decision == "", "station 4 remains fastest");
            }
            else
            {
                Check(result.Decision == "REASSIGN|WP002|" + origin + "|4|51.4", "allocation");
                Check(result.Tx.StartsWith("ACCEPT_PROPOSAL|"), "award");
            }
            Check(Scan(a,m).Tx == "", "one negotiation per delayed piece");
            Console.WriteLine("Station " + origin + " " + result.Status + " " + result.Decision);
        }

        // Long identifiers exercise the full application payload on both peers.
        string taskId = new string('A', 31) + "Z";
        string task = taskId + "|1|100|16|-1";
        var source = new StationAgent();
        var provider = new StationAgent();
        Scan(source, Sample(1, 6, true, task));
        Scan(provider, Sample(4, 12, false));
        var frame = Scan(source, Sample(1, 12, true, task)).Tx;
        Check(frame.Length > 80 && frame.Length <= 240 && frame.EndsWith(task), "full CFP");
        var reply = Receive(provider, 1, frame).Tx;
        Check(reply == "PROPOSE|" + frame.Split('|')[1] + "|" + taskId + "|51.4", "full proposal");
        Receive(source, 4, reply);
        var selection = Scan(source, Sample(1, 14, true, task));
        Check(selection.Decision == "REASSIGN|" + taskId + "|1|4|51.4", "full decision");
        Check(selection.Tx.EndsWith("|" + taskId + "|4"), "full award");

        string request;
        var agent = Open(out request);
        var idle = new StationAgent();
        var loading = Sample(2,12,false);
        loading.Buffer = 3;
        Scan(idle, loading);
        Check(Receive(idle,1,request).Tx.EndsWith("BUFFER_FULL"), "full buffer refusal");
        loading = Sample(2,12,false);
        loading.Type = 2;
        Scan(idle,loading);
        Check(Receive(idle,1,request).Tx.EndsWith("INCOMPATIBLE"), "type refusal");
        Check(Receive(agent,3,request.Replace("WP002","WP009")).Tx.EndsWith("UNAVAILABLE"),
              "respond during own call");
        Check(Receive(agent,1,request).Tx=="", "ignore own broadcast");
        Check(Receive(agent,4,"PROPOSE|bad").Tx=="","invalid envelope");
        Check(Scan(agent,Sample(1,14,true)).Status=="PLAN_RETAINED","timeout");
        agent = Open(out request);
        foreach (int i in new [] { 4, 3 })
            Receive(agent,i,"PROPOSE|"+request.Split('|')[1]+"|WP002|75");
        Check(Scan(agent,Sample(1,14,true)).Decision=="REASSIGN|WP002|1|3|75","tie break");
        agent = Open(out request);
        Receive(agent,3,"PROPOSE|"+request.Split('|')[1]+"|WP002|150");
        Check(Scan(agent,Sample(1,14,true)).Status=="PLAN_RETAINED","preserve faster plan");
        agent = Open(out request);
        Receive(agent,3,"PROPOSE|"+request.Split('|')[1]+"|WP002|65");
        Check(Scan(agent,Sample(1,16,true)).Decision=="","released workpiece locked");
        agent = Open(out request);
        Check(Scan(agent,Sample(1,13,true,"WP002|1|100|16|4")).Decision=="","changed assignment");
        Check(Scan(agent,Sample(1,14,true,"WP002|1|100|16|4")).Status=="STALE_TASK","stale result");
        Scan(agent,Sample(1,0,false));
        Check(!agent.Violation && agent.Delay==0,"reset");
        Scan(agent,Sample(1,6,true,"NONE"));
        Check(Scan(agent,Sample(1,12,true,"NONE")).Status=="NO_ELIGIBLE_TASK","no candidate");
        var bad = Sample(1,13,true);
        bad.Quality=false;
        Check(Scan(agent,bad).Status=="INVALID_SAMPLE","quality");
        Console.WriteLine(checks+" assertions passed");
    }
}
