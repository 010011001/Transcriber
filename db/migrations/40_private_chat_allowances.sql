-- Private Starter/Creator chat. Durable quota, credits and ledger commit together.
-- Publishing/Chat API/booking permissions remain separate Pro entitlements.
CREATE TABLE IF NOT EXISTS public.private_chat_charges (
 session_id uuid PRIMARY KEY,
 user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
 period date NOT NULL CHECK (extract(day FROM period)=1),
 tier text NOT NULL,
 credits numeric NOT NULL CHECK (credits>0),
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS private_chat_charges_owner_month ON public.private_chat_charges(user_id,period);
ALTER TABLE public.private_chat_charges ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.private_chat_charges FROM anon,authenticated;
GRANT ALL ON public.private_chat_charges TO service_role;

CREATE OR REPLACE FUNCTION public.private_chat_usage(p_owner uuid,p_session uuid DEFAULT NULL)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=public AS $$
DECLARE p public.profiles; m date; n integer; lim integer; eligible boolean;
BEGIN
 SELECT * INTO p FROM public.profiles WHERE id=p_owner;
 IF NOT FOUND THEN RETURN jsonb_build_object('error','not_entitled'); END IF;
 eligible:=p.subscription_tier IN ('starter','creator','pro','basic') OR
   (p.subscription_tier='free' AND p.trial_ends_at>now());
 IF NOT eligible THEN RETURN jsonb_build_object('error','not_entitled'); END IF;
 m:=date_trunc('month',now() AT TIME ZONE 'UTC')::date;
 lim:=CASE p.subscription_tier WHEN 'starter' THEN 50 WHEN 'basic' THEN 50 WHEN 'creator' THEN 200 ELSE NULL END;
 SELECT count(*) INTO n FROM public.private_chat_charges WHERE user_id=p_owner AND period=m;
 RETURN jsonb_build_object('limit',lim,'used',n,'remaining',CASE WHEN lim IS NULL THEN NULL ELSE greatest(0,lim-n) END,
   'period',m,'resets_at',(m+interval '1 month') AT TIME ZONE 'UTC','credits_per_conversation',1,
   'billed',EXISTS(SELECT 1 FROM public.private_chat_charges WHERE session_id=p_session AND user_id=p_owner));
END $$;

CREATE OR REPLACE FUNCTION public.charge_private_chat(p_owner uuid,p_session uuid)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=public AS $$
DECLARE p public.profiles; usage jsonb; owner uuid; trial numeric; sub numeric; addon numeric;
 take_trial numeric; take_sub numeric; take_addon numeric; balance numeric;
BEGIN
 -- Callers also take the shared Redis credit lock used by existing grants/
 -- deductions; row locking makes quota and charge idempotency one transaction.
 SELECT * INTO p FROM public.profiles WHERE id=p_owner FOR UPDATE;
 IF NOT FOUND THEN RETURN jsonb_build_object('error','not_entitled'); END IF;
 SELECT user_id INTO owner FROM public.private_chat_charges WHERE session_id=p_session;
 IF FOUND THEN
   IF owner<>p_owner THEN RETURN jsonb_build_object('error','session_not_found'); END IF;
   RETURN jsonb_build_object('charged',0,'duplicate',true);
 END IF;
 usage:=public.private_chat_usage(p_owner,p_session);
 IF usage?'error' THEN RETURN usage; END IF;
 IF (usage->>'remaining')::integer=0 THEN RETURN jsonb_build_object('error','monthly_chat_limit','usage',usage); END IF;
 trial:=CASE WHEN p.subscription_tier='free' AND p.trial_ends_at>now() THEN greatest(0,coalesce(p.trial_credits,0)) ELSE 0 END;
 sub:=greatest(0,coalesce(p.sub_credits,0));addon:=greatest(0,coalesce(p.addon_credits,0));
 IF trial+sub+addon<1 THEN RETURN jsonb_build_object('error','no_credits'); END IF;
 take_trial:=least(1,trial);take_sub:=least(1-take_trial,sub);take_addon:=1-take_trial-take_sub;
 UPDATE public.profiles SET trial_credits=coalesce(trial_credits,0)-take_trial,
   sub_credits=coalesce(sub_credits,0)-take_sub,addon_credits=coalesce(addon_credits,0)-take_addon WHERE id=p_owner;
 INSERT INTO public.private_chat_charges(session_id,user_id,period,tier,credits)
 VALUES(p_session,p_owner,(usage->>'period')::date,p.subscription_tier,1);
 balance:=coalesce(p.free_credits,0)+coalesce(p.trial_credits,0)+coalesce(p.sub_credits,0)+coalesce(p.addon_credits,0)-1;
 INSERT INTO public.credit_transactions(user_id,delta,reason,balance_after,metadata)
 VALUES(p_owner,-1,'premium_feature',balance,jsonb_build_object('service','private_chat','session_id',p_session,
   'trial',take_trial,'subscription',take_sub,'addon',take_addon));
 RETURN jsonb_build_object('charged',1,'duplicate',false);
END $$;
REVOKE ALL ON FUNCTION public.private_chat_usage(uuid,uuid),public.charge_private_chat(uuid,uuid) FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.private_chat_usage(uuid,uuid),public.charge_private_chat(uuid,uuid) TO service_role;
