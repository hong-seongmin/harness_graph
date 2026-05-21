// harnessGraph demo Neo4j queries.
// These queries are read-only and assume demo repos have been imported.

// Repo overview graph: harness entities and evidence anchors.
MATCH (repo:Repo {id: "repo:oh-my-codex"})
MATCH (n:HarnessGraphNode {repo_id: "oh-my-codex"})
WHERE n.type IN ["Repo", "Skill", "Command", "AgentRole", "Hook", "Workflow", "WorkflowStep", "PluginSurface", "Evidence"]
WITH collect(n)[0..250] AS nodes
OPTIONAL MATCH (source)-[rel]->(target)
WHERE source IN nodes AND target IN nodes
RETURN nodes, collect(rel) AS relationships;

// Workflow graph: workflows, ordered steps, commands, and supporting evidence.
MATCH (n:HarnessGraphNode {repo_id: "oh-my-codex"})
WHERE n.type IN ["Repo", "Workflow", "WorkflowStep", "AgentRole", "Skill", "Command", "Evidence"]
WITH collect(n)[0..250] AS nodes
OPTIONAL MATCH (source)-[rel]->(target)
WHERE source IN nodes
  AND target IN nodes
  AND type(rel) IN ["HAS_WORKFLOW", "HAS_STEP", "ENFORCES", "IMPLEMENTS", "MENTIONS", "SUPPORTED_BY"]
RETURN nodes, collect(rel) AS relationships;

// Skill-command graph: skills that define or mention commands.
MATCH (skill:Skill {repo_id: "oh-my-codex"})-[rel:DEFINES_COMMAND|IMPLEMENTS|MENTIONS]->(target)
WHERE target:Command OR target:Workflow
RETURN skill, rel, target
LIMIT 100;

// Evolution graph: commits, change events, touched files, and git evidence.
MATCH (repo:Repo {id: "repo:oh-my-codex"})-[:EVOLVED_IN]->(commit:Commit)
MATCH (commit)-[rel:INTRODUCED|MODIFIED|AFFECTED|TOUCHED]->(target)
RETURN repo, commit, rel, target
ORDER BY commit.date DESC
LIMIT 150;

// Comparison graph: cross-repo similarities and differences.
MATCH (left:HarnessGraphNode)-[rel:SIMILAR_TO|DIFFERS_FROM]->(right:HarnessGraphNode)
RETURN left, rel, right
LIMIT 100;
