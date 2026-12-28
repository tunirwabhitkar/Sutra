import requests
import streamlit as st

HITL_URL = "http://sre-agent-engine:8003/hitl"
HTTP_OK = 200


def main():
    st.set_page_config(page_title="SRE HITL Review", layout="wide")
    st.title("Autonomous AI SRE — HITL Review UI")

    operator_role = st.selectbox("Operator role", ["sre-operator", "admin"])
    operator_token = st.text_input("Operator token", type="password")
    if not operator_token:
        st.info("Enter your operator token to load remediation requests.")
        return
    headers = _auth_headers(operator_role, operator_token)

    st.header("Pending Remediation Requests")

    try:
        resp = requests.get(f"{HITL_URL}/remediation/requests", headers=headers, timeout=5)
        if resp.status_code != HTTP_OK:
            st.error(f"Unable to load requests (HTTP {resp.status_code}).")
            return
        requests_list = resp.json()
    except requests.RequestException:
        st.error("Unable to reach the HITL gateway.")
        return

    pending = [r for r in requests_list if r.get("status") == "PENDING_APPROVAL"]

    if not pending:
        st.info("No pending remediation requests.")
    else:
        for req in pending:
            with st.expander(f"{req['id']} — {req['command']}"):
                st.write(f"**Incident:** {req.get('incident_id')}")
                st.write(f"**Command:** {req['command']}")
                st.write(f"**Args:** {' '.join(req.get('args', []))}")
                st.write(f"**Status:** {req.get('status')}")
                st.write(f"**Created:** {req.get('created_at')}")

                col1, col2 = st.columns(2)
                with col1:
                    if st.button("Approve", key=f"approve_{req['id']}"):
                        _act(req["id"], "approve", operator_role, operator_token)
                with col2:
                    if st.button("Reject", key=f"reject_{req['id']}"):
                        _act(req["id"], "reject", operator_role, operator_token)


def _auth_headers(operator_role: str, operator_token: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {operator_token}",
        "X-Operator-Role": operator_role,
    }


def _act(req_id: str, action: str, operator_role: str, operator_token: str):
    try:
        resp = requests.post(
            f"{HITL_URL}/remediation/requests/{req_id}/{action}",
            json={"action": action, "operator": operator_role},
            headers=_auth_headers(operator_role, operator_token),
            timeout=5,
        )
        if resp.status_code == HTTP_OK:
            st.success(f"Remediation {req_id} {action}d.")
            st.rerun()
        else:
            st.error(f"Request failed (HTTP {resp.status_code}).")
    except requests.RequestException:
        st.error("Unable to reach the HITL gateway.")


if __name__ == "__main__":
    main()
