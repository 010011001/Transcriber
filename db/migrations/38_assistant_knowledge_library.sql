-- Full documents remain private; only explicitly enabled profile links feed chat.
CREATE TABLE IF NOT EXISTS public.knowledge_documents (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
 title text NOT NULL, filename text NOT NULL,
 content text NOT NULL DEFAULT '', checksum text NOT NULL DEFAULT '',
 pending_content text, pending_checksum text, job_token uuid,
 revision integer NOT NULL DEFAULT 0,
 status text NOT NULL DEFAULT 'queued' CHECK(status IN ('queued','ready','failed')),
 error_code text, created_at timestamptz NOT NULL DEFAULT now(),
 updated_at timestamptz NOT NULL DEFAULT now(), UNIQUE(id,user_id)
);
CREATE INDEX IF NOT EXISTS knowledge_documents_owner ON public.knowledge_documents(user_id);
ALTER TABLE public.knowledge_documents ADD COLUMN IF NOT EXISTS tags text[] NOT NULL DEFAULT '{}';
CREATE TABLE IF NOT EXISTS public.knowledge_chunks (
 document_id uuid NOT NULL REFERENCES public.knowledge_documents(id) ON DELETE CASCADE,
 ordinal integer NOT NULL, content text NOT NULL,
 search_vector tsvector GENERATED ALWAYS AS (to_tsvector('english',content)) STORED,
 PRIMARY KEY(document_id,ordinal)
);
CREATE INDEX IF NOT EXISTS knowledge_chunks_search ON public.knowledge_chunks USING gin(search_vector);
CREATE TABLE IF NOT EXISTS public.assistant_document_links (
 document_id uuid NOT NULL, profile_id uuid NOT NULL REFERENCES public.assistant_profiles(id) ON DELETE CASCADE,
 user_id uuid NOT NULL, enabled boolean NOT NULL DEFAULT false,
 PRIMARY KEY(document_id,profile_id),
 FOREIGN KEY(document_id,user_id) REFERENCES public.knowledge_documents(id,user_id) ON DELETE CASCADE
);
CREATE OR REPLACE FUNCTION public.check_document_profile_owner() RETURNS trigger
LANGUAGE plpgsql SET search_path=public AS $$
BEGIN
 IF NOT EXISTS(SELECT 1 FROM assistant_profiles WHERE id=NEW.profile_id AND user_id=NEW.user_id AND mode='voice')
 THEN RAISE EXCEPTION 'Assistant not found'; END IF;
 RETURN NEW;
END $$;
DROP TRIGGER IF EXISTS document_profile_owner ON public.assistant_document_links;
CREATE TRIGGER document_profile_owner BEFORE INSERT OR UPDATE ON public.assistant_document_links
 FOR EACH ROW EXECUTE FUNCTION public.check_document_profile_owner();
ALTER TABLE public.knowledge_documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.knowledge_chunks ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.assistant_document_links ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.knowledge_documents,public.knowledge_chunks,public.assistant_document_links FROM anon,authenticated;
GRANT ALL ON public.knowledge_documents,public.knowledge_chunks,public.assistant_document_links TO service_role;

CREATE OR REPLACE FUNCTION public.stage_knowledge_document(
 p_owner uuid,p_profile uuid,p_title text,p_filename text,p_content text,p_checksum text,p_existing uuid DEFAULT NULL
) RETURNS jsonb LANGUAGE plpgsql SET search_path=public AS $$
DECLARE target uuid; token uuid; used_bytes bigint; total_docs bigint; queued_docs bigint;
BEGIN
 PERFORM pg_advisory_xact_lock(hashtextextended(p_owner::text,0));
 IF NOT EXISTS(SELECT 1 FROM assistant_profiles WHERE id=p_profile AND user_id=p_owner AND mode='voice')
 THEN RAISE EXCEPTION 'Assistant not found'; END IF;
 IF p_existing IS NOT NULL THEN
  SELECT id INTO target FROM knowledge_documents WHERE id=p_existing AND user_id=p_owner;
  IF target IS NULL THEN RAISE EXCEPTION 'Document not found'; END IF;
 ELSE
  SELECT id INTO target FROM knowledge_documents WHERE user_id=p_owner AND (checksum=p_checksum OR pending_checksum=p_checksum) LIMIT 1;
  IF target IS NOT NULL THEN
   INSERT INTO assistant_document_links(document_id,profile_id,user_id) VALUES(target,p_profile,p_owner) ON CONFLICT DO NOTHING;
   RETURN (SELECT jsonb_build_object('id',id,'job_token',job_token,'status',status,'duplicate',true) FROM knowledge_documents WHERE id=target);
  END IF;
 END IF;
 SELECT coalesce(sum(octet_length(content)+coalesce(octet_length(pending_content),0)),0),count(*),count(*) FILTER(WHERE status='queued')
 INTO used_bytes,total_docs,queued_docs FROM knowledge_documents WHERE user_id=p_owner;
 IF used_bytes+octet_length(p_content)>52428800 OR (target IS NULL AND total_docs>=1000)
 THEN RAISE EXCEPTION 'Knowledge storage limit exceeded'; END IF;
 IF queued_docs>=100 THEN RAISE EXCEPTION 'Wait for pending imports before uploading another batch'; END IF;
 token:=gen_random_uuid();
 IF target IS NULL THEN
  target:=gen_random_uuid();
  INSERT INTO knowledge_documents(id,user_id,title,filename,pending_content,pending_checksum,job_token)
   VALUES(target,p_owner,left(p_title,200),left(p_filename,240),p_content,p_checksum,token);
 ELSE
  UPDATE knowledge_documents SET pending_content=p_content,pending_checksum=p_checksum,job_token=token,
   status='queued',error_code=NULL,updated_at=now() WHERE id=target;
 END IF;
 INSERT INTO assistant_document_links(document_id,profile_id,user_id) VALUES(target,p_profile,p_owner) ON CONFLICT DO NOTHING;
 RETURN jsonb_build_object('id',target,'job_token',token,'status','queued','duplicate',false);
END $$;

CREATE OR REPLACE FUNCTION public.finish_knowledge_document(p_id uuid,p_token uuid,p_chunks jsonb)
RETURNS boolean LANGUAGE plpgsql SET search_path=public AS $$
DECLARE d knowledge_documents;
BEGIN
 SELECT * INTO d FROM knowledge_documents WHERE id=p_id FOR UPDATE;
 IF NOT FOUND OR d.job_token IS DISTINCT FROM p_token THEN RETURN false; END IF;
 DELETE FROM knowledge_chunks WHERE document_id=p_id;
 INSERT INTO knowledge_chunks(document_id,ordinal,content)
 SELECT p_id,(value->>'ordinal')::integer,value->>'content' FROM jsonb_array_elements(p_chunks);
 UPDATE knowledge_documents SET content=pending_content,checksum=pending_checksum,pending_content=NULL,
  pending_checksum=NULL,job_token=NULL,revision=revision+1,status='ready',error_code=NULL,updated_at=now() WHERE id=p_id;
 RETURN true;
END $$;

CREATE OR REPLACE FUNCTION public.search_assistant_knowledge(p_owner uuid,p_profile uuid,p_query text,p_limit integer DEFAULT 8)
RETURNS TABLE(document_id uuid,title text,ordinal integer,passage text,whole_document text)
LANGUAGE sql STABLE SET search_path=public AS $$
 WITH query AS (SELECT websearch_to_tsquery('english',regexp_replace(left(p_query,1500),'\s+',' OR ','g')) AS q)
 SELECT d.id,d.title,c.ordinal,c.content,CASE WHEN length(d.content)<=5000 THEN d.content ELSE '' END
 FROM knowledge_chunks c JOIN knowledge_documents d ON d.id=c.document_id
 JOIN assistant_document_links l ON l.document_id=d.id AND l.profile_id=p_profile AND l.user_id=p_owner
 JOIN assistant_profiles p ON p.id=l.profile_id AND p.user_id=p_owner
 CROSS JOIN query
 WHERE d.user_id=p_owner AND l.enabled AND d.revision>0
 AND (c.search_vector @@ q OR to_tsvector('english',d.title||' '||array_to_string(d.tags,' ')) @@ q)
 ORDER BY ts_rank_cd(c.search_vector,q)+4*ts_rank_cd(to_tsvector('english',d.title||' '||array_to_string(d.tags,' ')),q) DESC,c.ordinal
 LIMIT greatest(1,least(p_limit,20));
$$;
REVOKE ALL ON FUNCTION public.stage_knowledge_document(uuid,uuid,text,text,text,text,uuid),
 public.finish_knowledge_document(uuid,uuid,jsonb),public.search_assistant_knowledge(uuid,uuid,text,integer) FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.stage_knowledge_document(uuid,uuid,text,text,text,text,uuid),
 public.finish_knowledge_document(uuid,uuid,jsonb),public.search_assistant_knowledge(uuid,uuid,text,integer) TO service_role;
CREATE OR REPLACE FUNCTION public.retrieve_assistant_knowledge(p_owner uuid,p_profile uuid,p_query text,p_catalog boolean DEFAULT false)
RETURNS jsonb LANGUAGE plpgsql STABLE SET search_path=public AS $$
DECLARE total bigint; hits jsonb; page_number integer;
BEGIN
 IF NOT EXISTS(SELECT 1 FROM assistant_profiles WHERE id=p_profile AND user_id=p_owner AND mode='voice')
 THEN RAISE EXCEPTION 'Assistant not found'; END IF;
 SELECT count(*) INTO total FROM assistant_document_links l JOIN knowledge_documents d ON d.id=l.document_id
 WHERE l.profile_id=p_profile AND l.user_id=p_owner AND d.user_id=p_owner AND l.enabled AND d.revision>0;
 IF p_catalog THEN
  page_number:=greatest(1,coalesce((regexp_match(lower(p_query),'page[[:space:]]+([0-9]{1,3})'))[1]::integer,1));
  SELECT coalesce(jsonb_agg(row_to_json(x)),'[]'::jsonb) INTO hits FROM (
   SELECT d.id AS document_id,d.title FROM assistant_document_links l JOIN knowledge_documents d ON d.id=l.document_id
   WHERE l.profile_id=p_profile AND l.user_id=p_owner AND d.user_id=p_owner AND l.enabled AND d.revision>0 ORDER BY d.title,d.id LIMIT 60 OFFSET (page_number-1)*60
  ) x;
 ELSE
  SELECT coalesce(jsonb_agg(row_to_json(x)),'[]'::jsonb) INTO hits FROM search_assistant_knowledge(p_owner,p_profile,p_query,8) x;
 END IF;
 RETURN jsonb_build_object('total',total,'hits',hits);
END $$;
REVOKE ALL ON FUNCTION public.retrieve_assistant_knowledge(uuid,uuid,text,boolean) FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.retrieve_assistant_knowledge(uuid,uuid,text,boolean) TO service_role;
NOTIFY pgrst,'reload schema';
