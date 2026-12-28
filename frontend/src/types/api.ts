export interface HealthResponse {
  status: "ok";
}

export interface CapabilitiesResponse {
  supported_languages: string[];
  available_features: string[];
  repository_limits: {
    max_repository_files: number;
    max_file_size_bytes: number;
    max_total_download_bytes: number;
    max_github_api_requests: number;
    github_request_timeout_seconds: number;
  };
  analysis_limits: {
    max_concurrent_analyses: number;
    analysis_timeout_seconds: number;
    max_request_body_bytes: number;
  };
  cache: {
    type: string;
    ttl_seconds: number;
    max_entries: number;
    max_estimated_bytes: number;
  };
  ai: {
    enabled: boolean;
    status: string;
  };
}

export interface SourceLocation {
  start_line: number;
  end_line: number;
}

export interface FunctionParameter {
  name: string;
  kind: "positional_only" | "positional_or_keyword" | "keyword_only" | "var_positional" | "var_keyword";
  annotation: string | null;
  default: string | null;
}

export interface FunctionAnalysis {
  kind: "module_function" | "method" | "nested_function";
  name: string;
  qualified_name: string;
  is_async: boolean;
  parameters: FunctionParameter[];
  return_annotation: string | null;
  decorators: string[];
  docstring: string | null;
  location: SourceLocation;
}

export interface ClassAnalysis {
  name: string;
  qualified_name: string;
  bases: string[];
  decorators: string[];
  docstring: string | null;
  location: SourceLocation;
}

export interface ImportAnalysis {
  kind: "import" | "from_import";
  module: string | null;
  imported_name: string | null;
  alias: string | null;
  relative_level: number;
  scope: string;
  location: SourceLocation;
}

export interface ModuleVariableAnalysis {
  name: string;
  annotation: string | null;
  value: string | null;
  location: SourceLocation;
}

export interface FunctionCallAnalysis {
  expression: string;
  enclosing_scope: string;
  location: SourceLocation;
}

export interface EntryPointAnalysis {
  enclosing_scope: string;
  location: SourceLocation;
}

export interface PythonAnalysisStatistics {
  function_count: number;
  method_count: number;
  class_count: number;
  import_count: number;
  module_variable_count: number;
  function_call_count: number;
  async_function_count: number;
  nested_function_count: number;
  import_alias_count: number;
  source_line_count: number;
}

export interface PythonFileAnalysis {
  relative_path: string;
  status: "analyzed" | "unsupported" | "invalid" | "limit_exceeded";
  functions: FunctionAnalysis[];
  classes: ClassAnalysis[];
  imports: ImportAnalysis[];
  module_variables: ModuleVariableAnalysis[];
  calls: FunctionCallAnalysis[];
  entry_points: EntryPointAnalysis[];
  statistics: PythonAnalysisStatistics;
  warnings: string[];
}

export interface GraphNode {
  path: string;
  analysis_status: "analyzed" | "unsupported" | "invalid" | "limit_exceeded";
  is_entry_point: boolean;
}

export interface ImportOccurrence {
  source_path: string;
  line: number;
  import_type: "import" | "from_import";
  module: string | null;
  imported_name: string | null;
  alias: string | null;
  relative_level: number;
}

export interface DependencyEdge {
  source: string;
  target: string;
  imports: ImportOccurrence[];
}

export interface FileDependencyMetrics {
  path: string;
  incoming_dependency_count: number;
  outgoing_dependency_count: number;
  is_isolated: boolean;
  is_entry_point: boolean;
  pagerank: number | null;
}

export interface FileImportanceRanking {
  path: string;
  score: number;
  rank: number;
}

export interface ExternalImport {
  source_path: string;
  line: number;
  import_type: "import" | "from_import";
  module: string | null;
  imported_name: string | null;
  alias: string | null;
  relative_level: number;
  classification: "standard_library" | "likely_third_party";
  top_level_name: string;
}

export interface UnresolvedImport {
  source_path: string;
  line: number;
  import_type: "import" | "from_import";
  module: string | null;
  imported_name: string | null;
  alias: string | null;
  relative_level: number;
  reason: string;
}

export interface AmbiguousImportWarning {
  source_path: string;
  line: number;
  import_type: "import" | "from_import";
  module: string | null;
  imported_name: string | null;
  alias: string | null;
  relative_level: number;
  reason: string;
  candidate_paths: string[];
}

export interface DependencyAnalysisWarning {
  path: string;
  message: string;
}

export interface DependencyGraphStatistics {
  node_count: number;
  edge_count: number;
  internal_import_occurrence_count: number;
  external_import_count: number;
  unresolved_import_count: number;
  ambiguous_import_count: number;
  strongly_connected_component_count: number;
  circular_dependency_group_count: number;
  weakly_connected_component_count: number;
  isolated_file_count: number;
  pagerank_converged: boolean;
}

export interface DependencyGraphResult {
  nodes: GraphNode[];
  edges: DependencyEdge[];
  file_metrics: FileDependencyMetrics[];
  statistics: DependencyGraphStatistics;
  strongly_connected_components: string[][];
  circular_dependency_groups: string[][];
  weakly_connected_components: string[][];
  external_imports: ExternalImport[];
  unresolved_imports: UnresolvedImport[];
  ambiguous_import_warnings: AmbiguousImportWarning[];
  topological_order: string[] | null;
  dependency_first_order: string[] | null;
  most_imported_files: string[];
  file_importance_rankings: FileImportanceRanking[];
  analysis_warnings: DependencyAnalysisWarning[];
}

export interface AnalysisCoverage {
  retrieved_file_count: number;
  python_candidate_count: number;
  analyzed_python_file_count: number;
  skipped_file_count: number;
  failed_file_count: number;
}

export interface UnifiedAnalysisResult {
  repository_owner: string;
  repository_name: string;
  repository_description: string | null;
  repository_url: string;
  default_branch: string;
  commit_sha: string;
  retrieved_file_count: number;
  analyzed_python_file_count: number;
  skipped_file_count: number;
  failed_file_count: number;
  total_source_lines: number;
  function_count: number;
  method_count: number;
  class_count: number;
  import_count: number;
  entry_point_files: string[];
  file_analyses: PythonFileAnalysis[];
  dependency_graph: DependencyGraphResult;
  circular_dependency_groups: string[][];
  pagerank_importance_rankings: FileImportanceRanking[];
  external_imports: ExternalImport[];
  unresolved_imports: UnresolvedImport[];
  ambiguous_import_warnings: AmbiguousImportWarning[];
  analysis_warnings: DependencyAnalysisWarning[];
  coverage: AnalysisCoverage;
}

export interface ApiErrorPayload {
  error: {
    code: string;
    message: string;
  };
}
