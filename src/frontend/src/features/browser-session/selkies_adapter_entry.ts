import { installSelkiesClientAdapter } from "./adapter";
import { resolveSelkiesProfileId } from "./selkies_profile_id";
import { installViewerContext } from "./viewer_context";

const profileId = resolveSelkiesProfileId(window.location.search);
installViewerContext(window, profileId);
installSelkiesClientAdapter(window, profileId);
