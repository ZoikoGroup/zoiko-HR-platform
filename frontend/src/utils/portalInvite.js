/**
 * Sends a hire's pre-onboarding link. When their start date has passed (HR Admin BUG-27) the server asks first: HR is told
 * the date and can send the link anyway (the e-mail then leaves the old date out) or stop and correct the date.
 * Returns the server's answer, or null when HR chose not to send. `send` is hrService's sendOnboardingPortalInvite.
 */
export async function sendPortalInvite(send, hireId) {
  try {
    return await send(hireId);
  } catch (err) {
    if (err?.code !== "start_date_passed") throw err;
    if (!window.confirm(`${err.message}\n\nSend the link anyway? The email will not mention the start date.`)) return null;
    return send(hireId, { confirmPastStart: true });
  }
}
