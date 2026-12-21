import React, { useMemo } from "react";
import { MessageProcessor } from "@a2ui/web_core";
import { basicCatalog } from "@a2ui/web_core/catalogs/basic/v1";
import { A2uiSurface } from "@a2ui/react";

export function Surface({
  title,
  rows,
}: {
  title: string;
  rows: { label: string; value: string }[];
}) {
  const surface = useMemo(() => {
    const processor = new MessageProcessor([basicCatalog]);
    const children = ["heading", ...rows.map((_, i) => "row" + i)];
    processor.processMessages([
      {
        version: "1.0",
        createSurface: { surfaceId: "summary", catalogId: basicCatalog.id },
      },
      {
        version: "1.0",
        updateComponents: {
          surfaceId: "summary",
          components: [
            { id: "root", component: "Column", children },
            { id: "heading", component: "Text", text: title },
            ...rows.map((r, i) => ({
              id: "row" + i,
              component: "Text",
              text: r.label + " — " + r.value,
            })),
          ],
        },
      },
    ] as any);
    return processor.model.surfacesMap.get("summary");
  }, [title, rows]);
  return surface ? (
    <div className="generated">
      <A2uiSurface surface={surface} />
    </div>
  ) : null;
}
