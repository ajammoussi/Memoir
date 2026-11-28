import { useMemo, useState } from "react";
import { COLORS, getExtColor, getExtIcon } from "../data/theme";

// ─── Explorer tree row ──────────────────────────────────────────────
function TreeRow({
  item,
  depth,
  selectedId,
  onSelect,
  collapsedIds,
  onToggleExpand,
}) {
  const isFolder = item.type === "folder";
  const isExpanded = !collapsedIds.has(item.id);
  const isSelected = selectedId === item.id;
  const color = isFolder ? COLORS.accent : getExtColor(item.ext);
  const icon = getExtIcon(item.ext);

  const activate = () => {
    if (isFolder) {
      onToggleExpand(item.id);
      return;
    }
    onSelect(item);
  };

  return (
    <div
      role="treeitem"
      aria-expanded={isFolder ? isExpanded : undefined}
      aria-selected={isSelected}
      tabIndex={0}
      style={{
        ...styles.item,
        paddingLeft: 12 + depth * 14,
        background: isSelected ? COLORS.bgActive : "transparent",
        color: isSelected ? COLORS.text : COLORS.textDim,
      }}
      onClick={activate}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          activate();
        } else if (e.key === "ArrowRight" && isFolder && !isExpanded) {
          e.preventDefault();
          onToggleExpand(item.id);
        } else if (e.key === "ArrowLeft" && isFolder && isExpanded) {
          e.preventDefault();
          onToggleExpand(item.id);
        }
      }}
      onMouseEnter={(e) => {
        if (!isSelected) e.currentTarget.style.background = COLORS.bgHover;
      }}
      onMouseLeave={(e) => {
        if (!isSelected) e.currentTarget.style.background = "transparent";
      }}
    >
      <span style={{ ...styles.arrow, opacity: isFolder ? 1 : 0 }}>
        {isFolder ? (isExpanded ? "▾" : "▸") : ""}
      </span>
      <span style={{ fontSize: 13, marginRight: 5, color }}>{icon}</span>
      <span style={styles.name}>{item.name}</span>
      {item.collectionLabel && !isFolder && (
        <span style={styles.collectionTag} title={item.collectionLabel} />
      )}
      {isFolder && <span style={styles.countBadge}>{item.children?.length ?? 0}</span>}
    </div>
  );
}

function filterTree(tree, filterText, collectionId) {
  const needle = filterText.trim().toLowerCase();
  if (!needle && !collectionId) return tree;
  return tree
    .map((folder) => {
      const children = (folder.children || []).filter((child) => {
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

export default function LeftSidebar({
  selectedNodeId,
  onSelectNode,
  onSelectAction,
  fileTree = [],
  collections = [],
  actions = [],
  graphNodes = [],
  width,
}) {
  const [activeTab, setActiveTab] = useState("explorer");
  const [nodeKind, setNodeKind] = useState("documents");
  const [collapsedIds, setCollapsedIds] = useState(new Set());
  const [filterText, setFilterText] = useState("");
  const [activeCollectionId, setActiveCollectionId] = useState(null);

  const onToggleExpand = (id) => {
    setCollapsedIds((prev) => {
      const next = new Set(prev);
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
        .filter((node) => node.kind === "entity")
        .sort((a, b) => (b.degree ?? 0) - (a.degree ?? 0)),
    [graphNodes]
  );

  const activeCollection = collections.find((collection) => collection.id === activeCollectionId) || null;

  return (
    <div style={{ ...styles.sidebar, width }}>
      <div style={styles.tabRow} role="tablist">
        {[
          { key: "explorer", label: "Explorer" },
          { key: "themes", label: `Themes${collections.length ? ` (${collections.length})` : ""}` },
          { key: "actions", label: `Actions${actions.length ? ` (${actions.length})` : ""}` },
        ].map((tab) => (
          <button
            key={tab.key}
            type="button"
            role="tab"
            aria-selected={activeTab === tab.key}
            style={{ ...styles.tabBtn, ...(activeTab === tab.key ? styles.tabBtnActive : {}) }}
            onClick={() => setActiveTab(tab.key)}
          >
            {tab.label}
          </button>
        ))}
      </div>

      {activeTab === "explorer" && (
        <>
          <div style={styles.kindRow} role="group" aria-label="Node kinds">
            <button
              type="button"
              style={{ ...styles.kindBtn, ...(nodeKind === "documents" ? styles.kindBtnActive : {}) }}
              onClick={() => setNodeKind("documents")}
            >
              Documents
            </button>
            <button
              type="button"
              style={{ ...styles.kindBtn, ...(nodeKind === "entities" ? styles.kindBtnActive : {}) }}
              onClick={() => setNodeKind("entities")}
            >
              Entities ({entityNodes.length})
            </button>
          </div>

          {nodeKind === "documents" ? (
            <>
              <div style={styles.filterRow}>
                <input
                  type="text"
                  placeholder="Filter documents or topics…"
                  value={filterText}
                  onChange={(e) => setFilterText(e.target.value)}
                  style={styles.filterInput}
                  aria-label="Filter documents"
                />
              </div>

              {activeCollection && (
                <div style={styles.activeFilter}>
                  <span>Theme: {activeCollection.label}</span>
                  <button
                    type="button"
                    style={styles.clearFilter}
                    onClick={() => setActiveCollectionId(null)}
                    aria-label="Clear theme filter"
                  >
                    ✕
                  </button>
                </div>
              )}

              <div style={styles.treeContainer} role="tree" aria-label="Workspace documents">
                {filteredTree.length === 0 && (
                  <div style={styles.placeholderSmall}>
                    {fileTree.length === 0 ? "No documents indexed yet" : "No documents match this filter"}
                  </div>
                )}
                {filteredTree.map((folder) => (
                  <div key={folder.id}>
                    <TreeRow
                      item={folder}
                      depth={0}
                      selectedId={selectedNodeId}
                      onSelect={onSelectNode}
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
                          onSelect={onSelectNode}
                          collapsedIds={collapsedIds}
                          onToggleExpand={onToggleExpand}
                        />
                      ))}
                  </div>
                ))}
              </div>
            </>
          ) : (
            <div style={styles.treeContainer} role="tree" aria-label="Workspace entities">
              {entityNodes.length === 0 && <div style={styles.placeholderSmall}>No entities extracted yet</div>}
              {entityNodes.map((node) => (
                <div
                  key={node.id}
                  role="treeitem"
                  aria-selected={selectedNodeId === node.id}
                  tabIndex={0}
                  style={{
                    ...styles.item,
                    background: selectedNodeId === node.id ? COLORS.bgActive : "transparent",
                    color: selectedNodeId === node.id ? COLORS.text : COLORS.textDim,
                  }}
                  onClick={() => onSelectNode?.(node)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === " ") {
                      e.preventDefault();
                      onSelectNode?.(node);
                    }
                  }}
                >
                  <span style={styles.arrow}>✦</span>
                  <span style={{ ...styles.name, color: COLORS.accentCyan }}>{node.label}</span>
                  <span style={styles.entityKind}>{node.entityType || "entity"}</span>
                  <span style={styles.countBadge}>{node.degree ?? 0}</span>
                </div>
              ))}
            </div>
          )}
        </>
      )}

      {activeTab === "themes" && (
        <div style={styles.treeContainer}>
          {collections.length === 0 && <div style={styles.placeholderSmall}>No themes computed yet</div>}
          {collections.map((collection) => {
            const isActive = collection.id === activeCollectionId;
            return (
              <button
                key={collection.id}
                type="button"
                style={{ ...styles.themeCard, ...(isActive ? styles.themeCardActive : {}) }}
                onClick={() => {
                  setActiveCollectionId(isActive ? null : collection.id);
                  setNodeKind("documents");
                  setActiveTab("explorer");
                }}
              >
                <div style={styles.themeHead}>
                  <span style={styles.themeLabel}>{collection.label}</span>
                  <span style={styles.countBadge}>{collection.doc_count ?? 0}</span>
                </div>
                {collection.summary && <div style={styles.themeSummary}>{collection.summary}</div>}
                {Array.isArray(collection.top_topics) && collection.top_topics.length > 0 && (
                  <div style={styles.chipRow}>
                    {collection.top_topics.slice(0, 5).map((topic) => (
                      <span key={topic} style={styles.chip}>{topic}</span>
                    ))}
                  </div>
                )}
              </button>
            );
          })}
        </div>
      )}

      {activeTab === "actions" && (
        <div style={styles.treeContainer}>
          {actions.length === 0 && <div style={styles.placeholderSmall}>No open action items</div>}
          {actions.map((action) => (
            <button
              key={action.id}
              type="button"
              style={styles.actionCard}
              onClick={() => onSelectAction?.(action)}
            >
              <div style={styles.actionText}>{action.text}</div>
              <div style={styles.actionMeta}>
                <span style={styles.actionKind}>{action.kind}</span>
                {action.due_date && <span style={styles.dueBadge}>due {action.due_date}</span>}
                <span style={styles.actionDoc}>{action.file_name}</span>
              </div>
              {action.evidence_quote && <div style={styles.actionQuote}>“{action.evidence_quote}”</div>}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

const styles = {
  sidebar: {
    background: COLORS.bgPanel,
    borderRight: `1px solid ${COLORS.border}`,
    display: "flex",
    flexDirection: "column",
    overflow: "hidden",
    height: "100%",
  },
  tabRow: { display: "flex", borderBottom: `1px solid ${COLORS.border}`, padding: "0 2px" },
  tabBtn: {
    flex: 1,
    background: "none",
    border: "none",
    color: COLORS.textMuted,
    fontSize: 10,
    padding: "9px 4px",
    cursor: "pointer",
    borderBottom: "2px solid transparent",
    whiteSpace: "nowrap",
  },
  tabBtnActive: { color: COLORS.accentCyan, borderBottomColor: COLORS.accentCyan },
  kindRow: { display: "flex", gap: 4, padding: "8px 8px 0" },
  kindBtn: {
    flex: 1,
    background: "transparent",
    border: `1px solid ${COLORS.border}`,
    color: COLORS.textMuted,
    fontSize: 10,
    padding: "5px 6px",
    borderRadius: 5,
    cursor: "pointer",
  },
  kindBtnActive: { background: COLORS.bgActive, color: COLORS.text, borderColor: COLORS.accentCyan + "66" },
  filterRow: { padding: "8px 8px 4px" },
  filterInput: {
    width: "100%",
    background: COLORS.bgInput,
    border: `1px solid ${COLORS.border}`,
    borderRadius: 6,
    color: COLORS.text,
    fontSize: 12,
    padding: "6px 10px",
    outline: "none",
  },
  activeFilter: {
    display: "flex",
    alignItems: "center",
    justifyContent: "space-between",
    margin: "0 8px 6px",
    padding: "5px 8px",
    background: `${COLORS.accentCyan}12`,
    border: `1px solid ${COLORS.accentCyan}33`,
    borderRadius: 5,
    fontSize: 10,
    color: COLORS.accentCyan,
  },
  clearFilter: {
    background: "none",
    border: "none",
    color: COLORS.accentCyan,
    cursor: "pointer",
    fontSize: 11,
  },
  treeContainer: { flex: 1, overflowY: "auto", overflowX: "hidden", paddingBottom: 20 },
  item: {
    display: "flex",
    alignItems: "center",
    gap: 2,
    padding: "4px 8px",
    cursor: "pointer",
    fontSize: 12,
    transition: "background 0.1s",
    userSelect: "none",
  },
  arrow: { width: 14, fontSize: 10, color: COLORS.textMuted, textAlign: "center", flexShrink: 0 },
  name: { flex: 1, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" },
  entityKind: { fontSize: 9, color: COLORS.textFaint, marginRight: 4 },
  collectionTag: {
    width: 6,
    height: 6,
    borderRadius: "50%",
    background: COLORS.accentCyan,
    opacity: 0.7,
    marginRight: 4,
    flexShrink: 0,
  },
  countBadge: { fontSize: 9, color: COLORS.textMuted, minWidth: 14, textAlign: "right" },
  placeholderSmall: { padding: "20px 12px", fontSize: 11, color: COLORS.textMuted, textAlign: "center" },
  themeCard: {
    display: "block",
    width: "calc(100% - 16px)",
    margin: "8px 8px 0",
    textAlign: "left",
    background: COLORS.bgInput,
    border: `1px solid ${COLORS.border}`,
    borderRadius: 8,
    padding: "9px 10px",
    cursor: "pointer",
  },
  themeCardActive: { borderColor: `${COLORS.accentCyan}88`, background: `${COLORS.accentCyan}0f` },
  themeHead: { display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 },
  themeLabel: { fontSize: 12, fontWeight: 600, color: COLORS.text },
  themeSummary: { fontSize: 10, color: COLORS.textMuted, lineHeight: 1.5, marginTop: 4 },
  chipRow: { display: "flex", flexWrap: "wrap", gap: 4, marginTop: 6 },
  chip: {
    fontSize: 9,
    color: COLORS.textDim,
    background: COLORS.bgActive,
    border: `1px solid ${COLORS.border}`,
    padding: "2px 6px",
    borderRadius: 999,
  },
  actionCard: {
    display: "block",
    width: "calc(100% - 16px)",
    margin: "8px 8px 0",
    textAlign: "left",
    background: COLORS.bgInput,
    border: `1px solid ${COLORS.border}`,
    borderRadius: 8,
    padding: "9px 10px",
    cursor: "pointer",
  },
  actionText: { fontSize: 11, color: COLORS.text, lineHeight: 1.45 },
  actionMeta: { display: "flex", alignItems: "center", gap: 5, marginTop: 5, flexWrap: "wrap" },
  actionKind: {
    fontSize: 9,
    color: COLORS.accentYellow,
    border: `1px solid ${COLORS.accentYellow}44`,
    borderRadius: 999,
    padding: "1px 6px",
    textTransform: "uppercase",
  },
  dueBadge: {
    fontSize: 9,
    color: COLORS.accentOrange,
    border: `1px solid ${COLORS.accentOrange}44`,
    borderRadius: 999,
    padding: "1px 6px",
  },
  actionDoc: {
    fontSize: 9,
    color: COLORS.textMuted,
    overflow: "hidden",
    textOverflow: "ellipsis",
    whiteSpace: "nowrap",
    maxWidth: 100,
  },
  actionQuote: { fontSize: 9, color: COLORS.textFaint, lineHeight: 1.4, marginTop: 4 },
};
