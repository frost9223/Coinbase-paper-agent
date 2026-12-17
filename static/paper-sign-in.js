// Keep /paper as the sign-in callback without starting the simulator or portfolio sync.
import { setupPaperAccount } from "./paper-account.js?v=6";

await setupPaperAccount();
