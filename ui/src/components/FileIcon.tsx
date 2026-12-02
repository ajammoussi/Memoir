import type { NodeKind } from "../types";
import {
  IconAudio,
  IconCode,
  IconDoc,
  IconFile,
  IconImage,
  IconLayers,
  IconPdf,
  IconTable,
  type IconProps,
} from "./icons";
import { extKind } from "../data/theme";

interface FileIconProps extends IconProps {
  ext?: string | null;
  kind?: NodeKind;
}

export default function FileIcon({ ext, kind = "document", size = 14, ...rest }: FileIconProps) {
  const type = kind === "entity" ? "entity" : extKind(ext);
  const common: IconProps = { size, ...rest };
  if (type === "entity") return <IconLayers {...common} />;
  if (type === "pdf") return <IconPdf {...common} />;
  if (type === "image") return <IconImage {...common} />;
  if (type === "table") return <IconTable {...common} />;
  if (type === "audio") return <IconAudio {...common} />;
  if (type === "doc") return <IconDoc {...common} />;
  if (type === "code") return <IconCode {...common} />;
  return <IconFile {...common} />;
}
