export interface ToolOpt {
  name: string;
  label: string;
  kind: 'int' | 'float' | 'bool' | 'text' | 'select' | 'password' | 'pages';
  default: unknown;
  min: number | null;
  max: number | null;
  choices: string[];
  required: boolean;
  help: string;
  max_len: number;
}

export interface ToolInfo {
  id: string;
  group: string;
  title: string;
  blurb: string;
  accepts: string[];
  min_files: number;
  max_files: number;
  ordered: boolean;
  note: string;
  options: ToolOpt[];
}

export interface ToolsCatalog {
  groups: { id: string; title: string }[];
  tools: ToolInfo[];
  max_mb: number;
}
