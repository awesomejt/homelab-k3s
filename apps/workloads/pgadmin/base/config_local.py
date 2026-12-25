# Managed by GitOps (homelab-k3s). Secrets come from Vault via External Secrets.
import os

AUTHENTICATION_SOURCES = ['ldap', 'internal']
LDAP_AUTO_CREATE_USER = True
LDAP_SERVER_URI = "ldap://192.168.50.50:3890"
LDAP_BIND_USER = "cn=admin,ou=people,dc=taylor,dc=lan"
LDAP_BIND_PASSWORD = os.environ["LDAP_BIND_PASSWORD"]
LDAP_USERNAME_ATTRIBUTE = "uid"
LDAP_BASE_DN = "ou=people,dc=taylor,dc=lan"
LDAP_SEARCH_BASE_DN = "ou=people,dc=taylor,dc=lan"
LDAP_SEARCH_FILTER = "(objectclass=*)"
LDAP_USE_STARTTLS = False
LDAP_CONNECTION_TIMEOUT = 10
