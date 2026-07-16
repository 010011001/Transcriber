/** Transcription task and status types. */

export interface Task {
  id: string;
  status: string;
}

export interface TaskStatus {
  task_id: string;
  status: string;
  step?: string;
  source_name?: string;
  source_type?: string;
  transcript?: string;
  duration?: string;
  completed_at?: number;
  error?: string;
  coach_mode?: string;
  coach_qa?: { question: string; answer: string; timestamp?: number }[];
  updated_balance?: {
    free_credits: number;
    trial_credits: number;
    sub_credits: number;
    addon_credits: number;
    total_credits: number;
  };
}

export interface RecentTask {
  task_id?: string;
  id?: string;
  source_name?: string;
  title?: string;
  source_type?: string;
  filename?: string;
  status: string;
  duration?: string;
  time?: string | number;
  credits_cost?: number;
  created_via?: string;
  created_at?: string;
  age_seconds?: number;
}
