export type View = 'anchor' | 'motion' | 'review' | 'publish';
export type Status = 'candidate' | 'approved' | 'rejected';
export interface Project { id: string; title: string; style: string; defaults: Settings; class_defaults?: Record<string, Partial<Settings>>; error?: string }
export interface Settings { fps: number; cadence: number; frames: number; seed: number }
export interface Point { name: string; x: number; y: number }
export interface Asset {
  id: string; revision: number; defaults?: Partial<Settings>; name: string; asset_class: string; description: string; identity: string;
  depiction: string; source_notes: string; rights: string; anchor_id: string | null; anchors: Point[];
}
export interface Anchor {
  id: string; asset_id: string; media_hash: string; status: Status; provenance: Record<string, unknown>;
}
export interface Frame { hash: string; ticks: number }
export interface Diagnostics { adjacent_change: number[]; loop_difference: number; warnings: string[]; method: string }
export interface Clip {
  id: string; asset_id: string; name: string; status: Status; fps: number; frames: Frame[];
  provenance: Record<string, unknown>; entry_state: string; exit_state: string;
  loop_requested: boolean; diagnostics?: Diagnostics;
}
export interface Publication { id: string; asset_id: string; version: string; hash: string; manifest: Record<string, unknown> }
export interface Job {
  id: string; project_id: string; state: string; can_resume?: boolean; reservation: number; error: string | null;
  plan: {kind: string; provider: string; direction: string; asset_id: string};
  output: {kind: string; id: string} | null; remote: Record<string, unknown> | null;
}
export interface ProjectState {
  id: string; project: Project; assets: Asset[]; anchors: Anchor[]; clips: Clip[];
  publications: Publication[]; jobs: Job[]; journal: {id: number; action: string; target: string; timestamp: number}[];
}
export interface Config {
  cloud_enabled: boolean; session_budget_cents: number; allocated_cents: number;
  openai_model: string; comfy_url: string; ffmpeg: string; ffprobe: string;
  credentials: {openai: boolean; fal: boolean}; credential_storage: string;
  workflows: {anchor: boolean; motion: boolean};
}
export interface Rectangle { x: number; y: number; width: number; height: number }
export interface GenerationPlan {
  schema_version: '1.0'; kind: 'anchor' | 'motion'; provider: 'openai' | 'fal' | 'comfyui';
  asset_id: string; expected_revision: number; direction: string; reference_id: string | null;
  settings: Settings; quality: string; background: string; loop_requested: boolean;
  editable_region: Rectangle | null; reservation_cents: number; acknowledge_external_processing: boolean;
  model: string; workflow_hash: string | null;
}
export interface PlanPreview { plan: GenerationPlan; plan_hash: string; warnings: string[]; beats: string[]; duration_seconds: number }
