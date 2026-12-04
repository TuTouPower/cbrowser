import { useEffect, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router";
import { Maximize2, Minimize2 } from "lucide-react";
import { useI18n } from "../../i18n";
import { useApiClient } from "../../shared/api/client_context";
import { Button } from "../../shared/ui";
import { useAllProfilesCollectionQuery } from "../profiles/useProfilesQuery";
import { SessionEntryPage } from "./SessionEntryPage";
import { SessionPane } from "./session_pane";
import { LayoutPicker } from "./layout_picker";
import { WindowPicker } from "./window_picker";
import { geometry, rectStyle } from "./workbench_layout";
import {
  chooseWindows,
  readWorkbench,
  rememberWorkbench,
  SPLIT_PATH,
  type Workbench,
} from "./workbench_state";

interface CanvasProps {
  model: Workbench;
  split: boolean;
  onChange: (model: Workbench) => void;
  onSelect: (ids: string[]) => void;
}

function SessionCanvas({ model, split, onChange, onSelect }: CanvasProps) {
  const client = useApiClient();
  const { t } = useI18n();
  const profiles = useAllProfilesCollectionQuery({}, client).data ?? [];
  const names = new Map(profiles.map((profile) => [profile.id, profile.name]));
  const [zoom, setZoom] = useState<string | null>(null);
  const enlarged =
    split && zoom !== null && model.ids.includes(zoom) ? zoom : null;
  const rects = geometry(model.layout).panes;
  const picker = (
    <WindowPicker
      profiles={profiles}
      selected={model.ids}
      onApply={(ids) => {
        setZoom(null);
        onSelect(ids);
      }}
    />
  );
  const activate = (id: string) => {
    if (split && model.active !== id) onChange({ ...model, active: id });
  };
  return (
    <div
      className="flex min-h-none flex-1 flex-col bg-stage"
      data-testid="wb-canvas"
    >
      {split && (
        <header className="flex shrink-0 items-center gap-xs border-b border-outline bg-surface-raised px-sm py-xs">
          {picker}
          <LayoutPicker
            ids={model.ids}
            layout={model.layout}
            names={names}
            onApply={(layout) => {
              setZoom(null);
              onChange({ ...model, layout });
            }}
          />
          <Button
            size="sm"
            className="ml-auto"
            aria-label={t(enlarged ? "wbRestore" : "wbEnlarge")}
            data-testid="wb-zoom"
            onClick={() => setZoom(enlarged ? null : model.active)}
          >
            {enlarged ? (
              <Minimize2
                aria-hidden="true"
                className="size-(--component-icon-sm-size)"
              />
            ) : (
              <Maximize2
                aria-hidden="true"
                className="size-(--component-icon-sm-size)"
              />
            )}
            <span className="hidden sm:inline">
              {t(enlarged ? "wbRestore" : "wbEnlarge")}
            </span>
          </Button>
        </header>
      )}
      <div className="relative min-h-none flex-1 overflow-hidden">
        {model.ids.map((id) => {
          const active = model.active === id;
          const visible = !enlarged || enlarged === id;
          return (
            <section
              key={id}
              data-testid="wb-pane"
              data-profile={id}
              data-active={active}
              aria-label={names.get(id) ?? t("sessTitle")}
              aria-hidden={!visible}
              inert={!visible}
              style={rectStyle(
                enlarged === id ? { x: 0, y: 0, w: 1, h: 1 } : rects.get(id)!,
              )}
              className={`absolute min-w-none overflow-hidden ${visible ? "" : "invisible"} ${split ? "p-2xs" : ""}`}
            >
              <div
                className={`h-full overflow-hidden ${split ? "rounded-md border " + (active ? "border-accent" : "border-outline") : ""}`}
              >
                <SessionPane
                  id={id}
                  profiles={profiles}
                  picker={picker}
                  split={split}
                  active={active}
                  enlarged={enlarged === id}
                  onActivate={() => activate(id)}
                  onEnlarge={() => {
                    activate(id);
                    setZoom(enlarged === id ? null : id);
                  }}
                  onRemove={() =>
                    onSelect(model.ids.filter((member) => member !== id))
                  }
                />
              </div>
            </section>
          );
        })}
      </div>
    </div>
  );
}

export function SessionPage() {
  const { profileId } = useParams<{ profileId: string }>();
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const split = !profileId && params.get("view") === "split";
  const [saved, setSaved] = useState(readWorkbench);
  const model = profileId
    ? chooseWindows(null, [profileId])
    : split
      ? saved
      : null;
  useEffect(() => {
    if (profileId) rememberWorkbench(null, profileId);
    else if (split && saved) rememberWorkbench(saved);
  }, [profileId, split, saved]);
  const save = (next: Workbench) => {
    rememberWorkbench(next);
    setSaved(next);
  };
  const select = (ids: string[]) => {
    const next = chooseWindows(model, ids);
    setSaved(next);
    rememberWorkbench(next);
    if (!next) navigate("/session");
    else if (!split) navigate(SPLIT_PATH);
  };
  if (!model) return <SessionEntryPage onSelectWindows={select} />;
  return (
    <SessionCanvas
      split={split}
      model={model}
      onChange={save}
      onSelect={select}
    />
  );
}
