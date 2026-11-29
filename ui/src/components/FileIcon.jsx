import {
  IconAudio,
  IconCode,
  IconDoc,
  IconFile,
  IconImage,
  IconLayers,
  IconPdf,
  IconTable,
} from "./icons";
import { extKind } from "../data/theme";

export default function FileIcon({ ext, kind = "document", size = 14, ...rest }) {
  const type = kind === "entity" ? "entity" : extKind(ext);
  const common = { size, ...rest };
  if (type === "entity") return <IconLayers {...common} />;
  if (type === "pdf") return <IconPdf {...common} />;
  if (type === "image") return <IconImage {...common} />;
  if (type === "table") return <IconTable {...common} />;
  if (type === "audio") return <IconAudio {...common} />;
  if (type === "doc") return <IconDoc {...common} />;
  if (type === "code") return <IconCode {...common} />;
  if (type === "text") return <IconFile {...common} />;
  return <IconFile {...common} />;
}
