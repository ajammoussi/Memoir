/**
 * Theme colors and utilities for the UI
 */

export const COLORS = {
  // Background colors
  bg: '#0a0a14',
  bgPanel: '#0e0e1c',
  bgHover: '#1a1a2e',
  bgActive: '#242444',
  bgInput: '#12121f',
  
  // Border colors
  border: '#2a2a44',
  borderSubtle: '#1a1a2a',
  borderFocus: '#4a9eff',
  
  // Text colors
  text: '#e8e8f0',
  textDim: '#b8b8cc',
  textMuted: '#8888aa',
  textFaint: '#555577',
  
  // Accent colors
  accent: '#4a9eff',
  accentCyan: '#4ae8ff',
  accentPurple: '#a855f7',
  accentPink: '#ec4899',
  accentGreen: '#10b981',
  accentYellow: '#fbbf24',
  accentOrange: '#f97316',
  accentRed: '#ef4444',
};

/**
 * Get color for file extension
 */
export function getExtColor(ext) {
  const colorMap = {
    // Programming languages
    js: COLORS.accentYellow,
    jsx: COLORS.accentYellow,
    ts: COLORS.accent,
    tsx: COLORS.accent,
    py: COLORS.accent,
    java: COLORS.accentOrange,
    cpp: COLORS.accentPink,
    c: COLORS.accentPink,
    go: COLORS.accentCyan,
    rs: COLORS.accentOrange,
    rb: COLORS.accentRed,
    php: COLORS.accentPurple,
    swift: COLORS.accentOrange,
    kt: COLORS.accentPurple,
    
    // Web
    html: COLORS.accentOrange,
    css: COLORS.accent,
    scss: COLORS.accentPink,
    sass: COLORS.accentPink,
    less: COLORS.accent,
    
    // Data & Config
    json: COLORS.accentYellow,
    yaml: COLORS.accentPurple,
    yml: COLORS.accentPurple,
    xml: COLORS.accentOrange,
    toml: COLORS.accentPurple,
    ini: COLORS.textMuted,
    conf: COLORS.textMuted,
    config: COLORS.textMuted,
    env: COLORS.accentGreen,
    
    // Documents
    md: COLORS.textDim,
    txt: COLORS.textDim,
    pdf: COLORS.accentRed,
    doc: COLORS.accent,
    docx: COLORS.accent,
    
    // Images
    png: COLORS.accentPink,
    jpg: COLORS.accentPink,
    jpeg: COLORS.accentPink,
    gif: COLORS.accentPink,
    svg: COLORS.accentYellow,
    webp: COLORS.accentPink,
    
    // Media
    mp4: COLORS.accentPurple,
    mp3: COLORS.accentCyan,
    wav: COLORS.accentCyan,
    avi: COLORS.accentPurple,
    mov: COLORS.accentPurple,
    
    // Archives
    zip: COLORS.textMuted,
    tar: COLORS.textMuted,
    gz: COLORS.textMuted,
    rar: COLORS.textMuted,
    
    // Folders
    folder: COLORS.accent,
  };
  
  return colorMap[ext?.toLowerCase()] || COLORS.textDim;
}

/**
 * Get emoji icon for file extension
 */
export function getExtIcon(ext) {
  const iconMap = {
    // Programming languages
    js: '⚡',
    jsx: '⚛️',
    ts: '📘',
    tsx: '⚛️',
    py: '🐍',
    java: '☕',
    cpp: '⚙️',
    c: '⚙️',
    go: '🐹',
    rs: '🦀',
    rb: '💎',
    php: '🐘',
    swift: '🦅',
    kt: '🎯',
    
    // Web
    html: '🌐',
    css: '🎨',
    scss: '🎨',
    sass: '🎨',
    less: '🎨',
    
    // Data & Config
    json: '📦',
    yaml: '⚙️',
    yml: '⚙️',
    xml: '📄',
    toml: '⚙️',
    ini: '⚙️',
    conf: '⚙️',
    config: '⚙️',
    env: '🔐',
    
    // Documents
    md: '📝',
    txt: '📄',
    pdf: '📕',
    doc: '📘',
    docx: '📘',
    
    // Images
    png: '🖼️',
    jpg: '🖼️',
    jpeg: '🖼️',
    gif: '🎬',
    svg: '🎨',
    webp: '🖼️',
    
    // Media
    mp4: '🎥',
    mp3: '🎵',
    wav: '🎵',
    avi: '🎥',
    mov: '🎥',
    
    // Archives
    zip: '📦',
    tar: '📦',
    gz: '📦',
    rar: '📦',
    
    // Folders
    folder: '📁',
  };
  
  return iconMap[ext?.toLowerCase()] || '📄';
}

/**
 * Get a color gradient for importance visualization
 */
export function getImportanceGradient(importance) {
  if (importance < 0.3) return COLORS.textFaint;
  if (importance < 0.5) return COLORS.textMuted;
  if (importance < 0.7) return COLORS.accentCyan;
  if (importance < 0.9) return COLORS.accent;
  return COLORS.accentPink;
}

/**
 * Format file size for display
 */
export function formatFileSize(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(1)} GB`;
}

/**
 * Format timestamp for display
 */
export function formatTimestamp(timestamp) {
  const date = new Date(timestamp);
  const now = new Date();
  const diffMs = now - date;
  const diffMins = Math.floor(diffMs / (1000 * 60));
  const diffHours = Math.floor(diffMs / (1000 * 60 * 60));
  const diffDays = Math.floor(diffMs / (1000 * 60 * 60 * 24));
  
  if (diffMins < 1) return 'just now';
  if (diffMins < 60) return `${diffMins}m ago`;
  if (diffHours < 24) return `${diffHours}h ago`;
  if (diffDays < 7) return `${diffDays}d ago`;
  
  return date.toLocaleDateString();
}
