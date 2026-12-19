import { useMemo, useState } from "react";
import type { ActionView, CollectionView, TreeEntry, TreeFolder, WorkspaceNode, WorkspaceStatus } from "../types";
import { getCollectionColor, getExtColor, relativeTime } from "../data/theme";
import { IconChevron, IconFolder, IconLayers } from "./icons";
import FileIcon from "./FileIcon";

interface TreeRowProps {
  item: TreeEntry;
  depth: number;
  selectedId?: string | null;
  onSelect: (node: WorkspaceNode) => void;
  collapsedIds: Set<string>;
  onToggleExpand: (id: string) => void;
}

function TreeRow({ item, depth, selectedId, onSelect, collapsedIds, onToggleExpand }: TreeRowProps) {
  const isFolder = item.type === "folder";
  const isExpanded = !collapsedIds.has(item.id);
  const isSelected = selectedId === item.id;

  const activate = () => {
    if (isFolder) onToggleExpand(item.id);
    else onSelect(item);
  };

  return (
    <button
      type="button"
      role="treeitem"
      aria-expanded={isFolder ? isExpanded : undefined}
      aria-selected={isSelected}
      className={`tree-row ${isFolder ? "folder" : ""} ${isSelected ? "selected" : ""}`}
      style={{ paddingLeft: 12 + depth * 14 }}
      onClick={activate}
      onKeyDown={(event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          activate();
        } else if (event.key === "ArrowRight" && isFolder && !isExpanded) {
          event.preventDefault();
          onToggleExpand(item.id);
        } else if (event.key === "ArrowLeft" && isFolder && isExpanded) {
          event.preventDefault();
          onToggleExpand(item.id);
        }
      }}
    >
      <span className={`tree-chevron ${isFolder && isExpanded ? "open" : ""}`} style={{ opacity: isFolder ? 1 : 0 }}>
        <IconChevron size={11} />
      </span>
      <span className="tree-icon" style={{ color: isFolder ? "var(--muted)" : getExtColor(item.ext) }}>
        {isFolder ? <IconFolder size={14} /> : <FileIcon ext={item.ext} />}
      </span>
      <span className="tree-name">{item.name}</span>
      {!isFolder && item.enriching && (
        <span className="enrich-dot" title="Mapping connections…" aria-label="Mapping connections" />
      )}
      {isFolder ? (
        <span className="tree-count">{item.children.length}</span>
      ) : (
        (item.numChunks ?? 0) > 0 && <span className="tree-count">{item.numChunks}</span>
      )}
    </button>
  );
}

function filterTree(tree: TreeFolder[], filterText: string, collectionId: string | null): TreeFolder[] {
  const needle = filterText.trim().toLowerCase();
  if (!needle && !collectionId) return tree;
  return tree
    .map((folder) => {
      const children = folder.children.filter((child) => {
        const nameMatch = !needle || child.name.toLowerCase().includes(needle);
        const topicMatch =
          needle && Array.isArray(child.topics)
            ? child.topics.some((topic) => topic.toLowerCase().includes(needle))
            : false;
        const collectionMatch = !collectionId || child.collectionId === collectionId;
        return (nameMatch || topicMatch) && collectionMatch;
      });
      return { ...folder, children };
    })
    .filter((folder) => folder.children.length > 0);
}

type LibraryTab = "library" | "themes" | "actions";
type NodeFilter = "documents" | "entities";

interface LeftSidebarProps {
  selectedNodeId?: string | null;
  onSelectNode?: (node: WorkspaceNode, chunkId?: string | null) => void;
  onSelectAction?: (action: ActionView) => void;
  fileTree?: TreeFolder[];
  collections?: CollectionView[];
  actions?: ActionView[];
  graphNodes?: WorkspaceNode[];
  workspaceStatus?: WorkspaceStatus | null;
  onAddSource?: () => void;
}

export default function LeftSidebar({
  selectedNodeId,
  onSelectNode,
  onSelectAction,
  fileTree = [],
  collections = [],
  actions = [],
  graphNodes = [],
  workspaceStatus = null,
  onAddSource,
}: LeftSidebarProps) {
  const [activeTab, setActiveTab] = useState<LibraryTab>("library");
  const [nodeKind, setNodeKind] = useState<NodeFilter>("documents");
  const [collapsedIds, setCollapsedIds] = useState<Set<string>>(new Set());
  const [filterText, setFilterText] = useState("");
  const [activeCollectionId, setActiveCollectionId] = useState<string | null>(null);

  const onToggleExpand = (id: string) => {
    setCollapsedIds((previous) => {
      const next = new Set(previous);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const filteredTree = useMemo(
    () => filterTree(fileTree, filterText, activeCollectionId),
    [fileTree, filterText, activeCollectionId]
  );

  const entityNodes = useMemo(
    () =>
      graphNodes
        .filter((node): node is WorkspaceNode => node.kind === "entity")
        .sort((a, b) => (b.degree ?? 0) - (a.degree ?? 0)),
    [graphNodes]
  );

  const activeJobs = (workspaceStatus?.jobs?.running ?? 0) + (workspaceStatus?.jobs?.queued ?? 0);
  const tabs: Array<{ key: LibraryTab; label: string }> = [
    { key: "library", label: "Library" },
    { key: "themes", label: `Themes${collections.length ? ` ${collections.length}` : ""}` },
    { key: "actions", label: `Actions${actions.length ? ` ${actions.length}` : ""}` },
  ];

  return (
    <aside className="library">
      <div className="library-tabs" role="tablist">
        {tabs.map((tab) => (
          <button
            key={tab.key}
            type="button"
            role="tab"
            aria-selected={activeTab === tab.key}
            className={`library-tab ${activeTab === tab.key ? "active" : ""}`}
            onClick={() => setActiveTab(tab.key)}
          >
            {tab.label}
          </button>
        ))}
      </div>

      {activeTab === "library" && (
        <>
          <div className="library-sub" role="group" aria-label="Node kinds">
            <button
              type="button"
              className={nodeKind === "documents" ? "active" : ""}
              onClick={() => setNodeKind("documents")}
            >
              Documents
              <span className="mono">
                {fileTree.reduce((sum, folder) => sum + folder.children.length, 0)}
              </span>
            </button>
            <button
              type="button"
              className={nodeKind === "entities" ? "active" : ""}
              onClick={() => setNodeKind("entities")}
            >
              Entities<span className="mono">{entityNodes.length}</span>
            </button>
          </div>

          {nodeKind === "documents" ? (
            <>
              <div className="library-filter">
                <input
                  type="text"
                  placeholder="Filter documents…"
                  value={filterText}
                  onChange={(event) => setFilterText(event.target.value)}
                  aria-label="Filter documents"
                />
              </div>
              <div className="library-scroll" role="tree" aria-label="Workspace documents">
                {filteredTree.length === 0 && (
                  <div className="tree-empty">
                    {fileTree.length === 0 ? "No documents indexed yet" : "No documents match this filter"}
                  </div>
                )}
                {filteredTree.map((folder) => (
                  <div key={folder.id}>
                    <TreeRow
                      item={folder}
                      depth={0}
                      selectedId={selectedNodeId}
                      onSelect={(node) => onSelectNode?.(node)}
                      collapsedIds={collapsedIds}
                      onToggleExpand={onToggleExpand}
                    />
                    {!collapsedIds.has(folder.id) &&
                      folder.children.map((child) => (
                        <TreeRow
                          key={child.id}
                          item={child}
                          depth={1}
                          selectedId={selectedNodeId}
                          onSelect={(node) => onSelectNode?.(node)}
                          collapsedIds={collapsedIds}
                          onToggleExpand={onToggleExpand}
                        />
                      ))}
                  </div>
                ))}
              </div>
            </>
          ) : (
            <div className="library-scroll" role="tree" aria-label="Workspace entities">
              {entityNodes.length === 0 && <div className="tree-empty">No entities extracted yet</div>}
              {entityNodes.map((node) => (
                <button
                  key={node.id}
                  type="button"
                  role="treeitem"
                  aria-selected={selectedNodeId === node.id}
                  className={`entity-row ${selectedNodeId === node.id ? "selected" : ""}`}
                  onClick={() => onSelectNode?.(node)}
                >
                  <span style={{ color: "var(--verdigris)", display: "inline-flex" }}>
                    <IconLayers size={14} />
                  </span>
                  <span className="tree-name">{node.label}</span>
                  <span className="entity-type">{node.entityType || "entity"}</span>
                  <span className="tree-count">{node.degree ?? 0}</span>
                </button>
              ))}
            </div>
          )}
        </>
      )}

      {activeTab === "themes" && (
        <div className="library-scroll">
          {collections.length === 0 && <div className="tree-empty">No themes computed yet</div>}
          {collections.map((collection) => {
            const isActive = collection.id === activeCollectionId;
            return (
              <button
                key={collection.id}
                type="button"
                className={`theme-row ${isActive ? "active" : ""}`}
                onClick={() => {
                  setActiveCollectionId(isActive ? null : collection.id);
                  setNodeKind("documents");
                  setActiveTab("library");
                }}
              >
                <div className="theme-head">
                  <span className="theme-dot" style={{ background: getCollectionColor(collection.label) ?? "var(--faint)" }} />
                  <span className="theme-label">{collection.label}</span>
                  <span className="tree-count">{collection.doc_count ?? 0}</span>
                </div>
                {collection.summary && <div className="theme-summary">{collection.summary}</div>}
              </button>
            );
          })}
        </div>
      )}

      {activeTab === "actions" && (
        <div className="library-scroll">
          {actions.length === 0 && <div className="tree-empty">No open action items</div>}
          {actions.map((action) => (
            <button key={action.id} type="button" className="action-row" onClick={() => onSelectAction?.(action)}>
              <span className="action-kind">{action.kind}</span>
              <div className="action-text">{action.text}</div>
              <div className="action-meta">
                {action.due_date && <span>due {action.due_date}</span>}
                {action.file_name && <span>{action.file_name}</span>}
              </div>
            </button>
          ))}
        </div>
      )}

      <div className="library-footer">
        <button type="button" className="ghost-btn library-add" onClick={onAddSource}>
          + Add source
        </button>
        <div className="activity-line">
          <span className="status-dot" style={{ background: activeJobs > 0 ? "var(--brass)" : "var(--faint)" }} />
          {activeJobs > 0 ? (
            <span className="active">
              Indexing {activeJobs} file{activeJobs === 1 ? "" : "s"}…
            </span>
          ) : (
            <span>Index idle · {relativeTime(workspaceStatus?.last_indexed_at)}</span>
          )}
        </div>
      </div>
    </aside>
  );
}
