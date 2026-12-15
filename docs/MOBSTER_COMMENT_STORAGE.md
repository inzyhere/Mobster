# Comment media and creator-owned storage

The existing **My uploads** attachment picker can select verified, already
published JPEG, PNG, WebP and GIF images from the platform or supported
creator-owned storage (Backblaze B2 and TeraBox). Comment rows reference the
existing catalogue asset; they do not create a second publication or a second
storage copy. The 5 MiB comment attachment admission bound applies to both
origins. The backend verifies the creator, completed upload version, authorized
connection, and healthy matching storage location. Delivery remains through
the existing provider-aware catalogue delivery adapter and its independent
authorization, version and provider-capability checks. Revocation, deletion,
withdrawal and storage unavailability deny new access.

Direct **Gallery** selection is different: server-side image normalization
removes embedded metadata before writing a private comment-only object.
It currently uses configured platform storage; no existing public creator
upload endpoint should be repurposed for this operation. Already published
assets are reused as-is, not re-encoded.

A future private BYOS gallery path must have a separate comment-only object
namespace and ledger, verified free-only capacity, exact version/integrity,
provider-approved private delivery to authorized viewers and moderators,
and explicit deletion authority or reconciliation. It must normalize before
upload, must not publish catalogue assets, and must never leak creator
credentials or silently fall back to paid or platform storage when a creator
has explicitly selected their own storage. Existing provider activation gates
remain unchanged; no TeraBox or Backblaze live capability is implied by this
change. No provider is connected or enabled automatically.
