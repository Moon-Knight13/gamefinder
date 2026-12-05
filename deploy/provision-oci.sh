#!/usr/bin/env bash
set -euo pipefail

# GameFinder OCI Free Tier Provisioning Script
# Run from OCI Cloud Shell after cloning the repo:
#   git clone https://github.com/Moon-Knight13/gamefinder.git
#   cd gamefinder
#   bash deploy/provision-oci.sh

# --- Configuration ---
COMPARTMENT_NAME="gamefinder"
VCN_NAME="gamefinder-vcn"
VCN_CIDR="10.0.0.0/16"
SUBNET_NAME="gamefinder-public"
SUBNET_CIDR="10.0.1.0/24"
IGW_NAME="gamefinder-igw"
RT_NAME="gamefinder-rt"
SL_NAME="gamefinder-sl"
INSTANCE_NAME="gamefinder"
SHAPE="VM.Standard.E2.1.Micro"
IMAGE_OS="Canonical Ubuntu"
IMAGE_VERSION="22.04"
SSH_KEY_PATH="$HOME/.ssh/gamefinder_oci"

# --- Pre-flight checks ---
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
CLOUD_INIT="$SCRIPT_DIR/cloud-init.yml"
if [[ ! -f "$CLOUD_INIT" ]]; then
    echo "ERROR: $CLOUD_INIT not found. Run from the repo root: bash deploy/provision-oci.sh"
    exit 1
fi

command -v oci >/dev/null 2>&1 || { echo "ERROR: OCI CLI not found. Run this in OCI Cloud Shell."; exit 1; }

echo "=== GameFinder OCI Provisioning ==="
echo ""

# --- Helper: idempotent get-or-create ---
get_or_create() {
    local name="$1" list_cmd="$2" create_cmd="$3"
    local existing
    existing=$(eval "$list_cmd") || true
    if [[ -n "$existing" && "$existing" != "null" ]]; then
        echo "  $name already exists: ${existing:0:80}" >&2
        echo "$existing"
    else
        echo "  Creating $name..." >&2
        eval "$create_cmd"
    fi
}

# --- 1. SSH Key ---
echo "1. SSH key"
if [[ -f "$SSH_KEY_PATH" ]]; then
    echo "  Key already exists at $SSH_KEY_PATH"
else
    ssh-keygen -t rsa -b 4096 -f "$SSH_KEY_PATH" -N "" -q
    echo "  Generated RSA-4096 key at $SSH_KEY_PATH"
fi

# --- 2. Tenancy OCID ---
echo "2. Tenancy"
TENANCY_OCID=$(oci iam tenancy get --query 'data.id' --raw-output 2>/dev/null || true)
if [[ -z "$TENANCY_OCID" ]]; then
    # Cloud Shell sets OCI_TENANCY
    TENANCY_OCID="${OCI_TENANCY:-}"
fi
if [[ -z "$TENANCY_OCID" ]]; then
    echo "ERROR: Cannot determine tenancy OCID. Ensure OCI CLI is configured."
    exit 1
fi
echo "  Tenancy: ${TENANCY_OCID:0:40}..."

# --- 3. Compartment ---
echo "3. Compartment"
COMP_OCID=$(get_or_create "$COMPARTMENT_NAME compartment" \
    "oci iam compartment list --compartment-id '$TENANCY_OCID' --name '$COMPARTMENT_NAME' --lifecycle-state ACTIVE --query 'data[0].id' --raw-output 2>/dev/null" \
    "oci iam compartment create --compartment-id '$TENANCY_OCID' --name '$COMPARTMENT_NAME' --description 'GameFinder bot resources' --query 'data.id' --raw-output")

if [[ -z "$COMP_OCID" || "$COMP_OCID" == "null" ]]; then
    echo "ERROR: Failed to get or create compartment."
    exit 1
fi

# Wait for compartment to become ACTIVE
echo "  Waiting for compartment to be ready..."
for i in $(seq 1 30); do
    STATE=$(oci iam compartment get --compartment-id "$COMP_OCID" --query 'data."lifecycle-state"' --raw-output 2>/dev/null || echo "UNKNOWN")
    if [[ "$STATE" == "ACTIVE" ]]; then
        break
    fi
    sleep 2
done

# --- 4. VCN ---
echo "4. VCN"
VCN_OCID=$(get_or_create "$VCN_NAME" \
    "oci network vcn list --compartment-id '$COMP_OCID' --display-name '$VCN_NAME' --lifecycle-state AVAILABLE --query 'data[0].id' --raw-output 2>/dev/null" \
    "oci network vcn create --compartment-id '$COMP_OCID' --display-name '$VCN_NAME' --cidr-blocks '[\"$VCN_CIDR\"]' --query 'data.id' --raw-output")

if [[ -z "$VCN_OCID" || "$VCN_OCID" == "null" ]]; then
    echo "ERROR: Failed to get or create VCN."
    exit 1
fi

# --- 5. Internet Gateway ---
echo "5. Internet gateway"
IGW_OCID=$(get_or_create "$IGW_NAME" \
    "oci network internet-gateway list --compartment-id '$COMP_OCID' --vcn-id '$VCN_OCID' --display-name '$IGW_NAME' --lifecycle-state AVAILABLE --query 'data[0].id' --raw-output 2>/dev/null" \
    "oci network internet-gateway create --compartment-id '$COMP_OCID' --vcn-id '$VCN_OCID' --display-name '$IGW_NAME' --is-enabled true --query 'data.id' --raw-output")

if [[ -z "$IGW_OCID" || "$IGW_OCID" == "null" ]]; then
    echo "ERROR: Failed to get or create internet gateway."
    exit 1
fi

# --- 6. Route Table ---
echo "6. Route table"
RT_OCID=$(get_or_create "$RT_NAME" \
    "oci network route-table list --compartment-id '$COMP_OCID' --vcn-id '$VCN_OCID' --display-name '$RT_NAME' --lifecycle-state AVAILABLE --query 'data[0].id' --raw-output 2>/dev/null" \
    "oci network route-table create --compartment-id '$COMP_OCID' --vcn-id '$VCN_OCID' --display-name '$RT_NAME' --route-rules '[{\"cidrBlock\":\"0.0.0.0/0\",\"networkEntityId\":\"$IGW_OCID\"}]' --query 'data.id' --raw-output")

if [[ -z "$RT_OCID" || "$RT_OCID" == "null" ]]; then
    echo "ERROR: Failed to get or create route table."
    exit 1
fi

# --- 7. Security List ---
echo "7. Security list"
DETECTED_IP=$(curl -sf --max-time 5 ifconfig.me 2>/dev/null || echo "")
if [[ -n "$DETECTED_IP" ]]; then
    echo "  Detected IP: $DETECTED_IP" >&2
    echo "  Enter your SSH source IP (or press Enter for $DETECTED_IP, or 'any' for 0.0.0.0/0):" >&2
    read -r USER_IP
    if [[ "$USER_IP" == "any" ]]; then
        MY_IP="0.0.0.0/0"
    elif [[ -n "$USER_IP" ]]; then
        MY_IP="$USER_IP/32"
    else
        MY_IP="$DETECTED_IP/32"
    fi
else
    echo "  Could not detect IP. Enter your SSH source IP (or 'any' for 0.0.0.0/0):" >&2
    read -r USER_IP
    if [[ "$USER_IP" == "any" ]]; then
        MY_IP="0.0.0.0/0"
    else
        MY_IP="$USER_IP/32"
    fi
fi
SL_OCID=$(get_or_create "$SL_NAME" \
    "oci network security-list list --compartment-id '$COMP_OCID' --vcn-id '$VCN_OCID' --display-name '$SL_NAME' --lifecycle-state AVAILABLE --query 'data[0].id' --raw-output 2>/dev/null" \
    "oci network security-list create --compartment-id '$COMP_OCID' --vcn-id '$VCN_OCID' --display-name '$SL_NAME' \
        --ingress-security-rules '[{\"source\":\"$MY_IP\",\"protocol\":\"6\",\"tcpOptions\":{\"destinationPortRange\":{\"min\":22,\"max\":22}}}]' \
        --egress-security-rules '[{\"destination\":\"0.0.0.0/0\",\"protocol\":\"all\"}]' \
        --query 'data.id' --raw-output")

if [[ -z "$SL_OCID" || "$SL_OCID" == "null" ]]; then
    echo "ERROR: Failed to get or create security list."
    exit 1
fi
echo "  SSH restricted to $MY_IP"

# --- 8. Subnet ---
echo "8. Subnet"
SUBNET_OCID=$(get_or_create "$SUBNET_NAME" \
    "oci network subnet list --compartment-id '$COMP_OCID' --vcn-id '$VCN_OCID' --display-name '$SUBNET_NAME' --lifecycle-state AVAILABLE --query 'data[0].id' --raw-output 2>/dev/null" \
    "oci network subnet create --compartment-id '$COMP_OCID' --vcn-id '$VCN_OCID' --display-name '$SUBNET_NAME' --cidr-block '$SUBNET_CIDR' --route-table-id '$RT_OCID' --security-list-ids '[\"$SL_OCID\"]' --query 'data.id' --raw-output")

if [[ -z "$SUBNET_OCID" || "$SUBNET_OCID" == "null" ]]; then
    echo "ERROR: Failed to get or create subnet."
    exit 1
fi

# --- 9. Availability Domain Detection ---
echo "9. Finding AD with $SHAPE capacity"
TARGET_AD=""
while IFS= read -r ad_name; do
    [[ -z "$ad_name" || "$ad_name" == "null" ]] && continue
    if oci compute shape list --compartment-id "$COMP_OCID" --availability-domain "$ad_name" --query "data[?shape=='$SHAPE'] | [0].shape" --raw-output 2>/dev/null | grep -q "$SHAPE"; then
        TARGET_AD="$ad_name"
        echo "  Found: $TARGET_AD"
        break
    fi
done < <(oci iam availability-domain list --compartment-id "$COMP_OCID" --query 'data[].name' --raw-output 2>/dev/null | tr -d '[]",' | tr ' ' '\n' | sed '/^$/d')

if [[ -z "$TARGET_AD" ]]; then
    echo "ERROR: $SHAPE not available in any AD. Check OCI free tier limits."
    exit 1
fi

# --- 10. Image OCID ---
echo "10. Finding Ubuntu $IMAGE_VERSION image for $SHAPE"
IMAGE_OCID=$(oci compute image list --compartment-id "$COMP_OCID" --shape "$SHAPE" \
    --operating-system "$IMAGE_OS" --operating-system-version "$IMAGE_VERSION" \
    --sort-by TIMECREATED --sort-order DESC --limit 1 \
    --query 'data[0].id' --raw-output 2>/dev/null)

if [[ -z "$IMAGE_OCID" || "$IMAGE_OCID" == "null" ]]; then
    echo "ERROR: No Ubuntu $IMAGE_VERSION image found for $SHAPE."
    exit 1
fi
echo "  Image: ${IMAGE_OCID:0:40}..."

# --- 11. Instance ---
echo "11. Instance"
INSTANCE_OCID=""
for state in RUNNING STARTING STOPPED PROVISIONING; do
    INSTANCE_OCID=$(oci compute instance list --compartment-id "$COMP_OCID" --display-name "$INSTANCE_NAME" \
        --lifecycle-state "$state" --query 'data[0].id' --raw-output 2>/dev/null || echo "")
    if [[ -n "$INSTANCE_OCID" && "$INSTANCE_OCID" != "null" ]]; then
        echo "  Instance already exists (state: $state): ${INSTANCE_OCID:0:40}..."
        break
    fi
    INSTANCE_OCID=""
done

if [[ -n "$INSTANCE_OCID" ]]; then
    echo "  Skipping launch."
else
    echo "  Launching instance (this takes 2-5 minutes)..."
    CLOUD_INIT_B64=$(base64 -w0 "$CLOUD_INIT")
    INSTANCE_OCID=$(oci compute instance launch \
        --compartment-id "$COMP_OCID" \
        --availability-domain "$TARGET_AD" \
        --shape "$SHAPE" \
        --display-name "$INSTANCE_NAME" \
        --image-id "$IMAGE_OCID" \
        --subnet-id "$SUBNET_OCID" \
        --assign-public-ip true \
        --ssh-authorized-keys-file "${SSH_KEY_PATH}.pub" \
        --user-data "$CLOUD_INIT_B64" \
        --query 'data.id' --raw-output)

    echo "  Waiting for RUNNING state..."
    oci compute instance get --instance-id "$INSTANCE_OCID" \
        --wait-for-state RUNNING --wait-interval-seconds 10 >/dev/null 2>&1 || true

    # Verify running
    STATE=$(oci compute instance get --instance-id "$INSTANCE_OCID" --query 'data."lifecycle-state"' --raw-output)
    if [[ "$STATE" != "RUNNING" ]]; then
        echo "ERROR: Instance in state $STATE, expected RUNNING."
        exit 1
    fi
    echo "  Instance is RUNNING."
fi

# --- 12. Public IP ---
echo "12. Public IP"
VNIC_OCID=$(oci compute instance list-vnics --instance-id "$INSTANCE_OCID" \
    --query 'data[0]."vnic-id"' --raw-output 2>/dev/null)
PUBLIC_IP=$(oci network vnic get --vnic-id "$VNIC_OCID" \
    --query 'data."public-ip"' --raw-output 2>/dev/null)

if [[ -z "$PUBLIC_IP" || "$PUBLIC_IP" == "null" ]]; then
    echo "ERROR: No public IP assigned."
    exit 1
fi
echo "  IP: $PUBLIC_IP"

# --- 13. Output ---
echo ""
echo "============================================"
echo "  GameFinder OCI Instance Provisioned"
echo "============================================"
echo ""
echo "Instance IP: $PUBLIC_IP"
echo ""
echo "SSH command:"
echo "  ssh -i $SSH_KEY_PATH ubuntu@$PUBLIC_IP"
echo ""
echo "=== GitHub Secrets ==="
echo "Add these at: Settings → Secrets and variables → Actions"
echo ""
echo "OCI_HOST=$PUBLIC_IP"
echo "OCI_USER=ubuntu"
echo ""
echo "OCI_SSH_KEY (paste entire block including BEGIN/END lines):"
cat "$SSH_KEY_PATH"
echo ""
echo "=== Next Steps ==="
echo "1. Add the three secrets above to your GitHub repo"
echo "2. SSH to the instance: ssh -i $SSH_KEY_PATH ubuntu@$PUBLIC_IP"
echo "3. Wait ~3 min for cloud-init to finish (Docker install)"
echo "4. Run: cd /opt/gamefinder && git clone https://github.com/Moon-Knight13/gamefinder.git . && bash deploy/first-deploy.sh"
echo ""
echo "Done."
