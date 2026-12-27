package com.linkedpipes.plugin.loader.scp;

import com.jcraft.jsch.JSch;
import com.jcraft.jsch.KeyPair;
import com.linkedpipes.etl.executor.api.v1.LpException;
import java.io.ByteArrayOutputStream;
import java.nio.charset.StandardCharsets;
import org.junit.jupiter.api.Assertions;
import org.junit.jupiter.api.Test;

/**
 * The key is checked before the connection is created, so no server is needed.
 */
public class ScpClientTest {

    @Test
    public void rejectPrivateKeyWithPassphrase() throws Exception {
        ByteArrayOutputStream stream = new ByteArrayOutputStream();
        KeyPair.genKeyPair(new JSch(), KeyPair.ED25519)
                .writeOpenSSHv1PrivateKey(stream, "secret".getBytes(StandardCharsets.UTF_8));
        assertRejected(stream.toString(StandardCharsets.UTF_8), "passphrase");
    }

    @Test
    public void rejectInvalidPrivateKey() {
        assertRejected("this is not a key", "Can't read the private key");
    }

    private void assertRejected(String privateKey, String expectedMessage) {
        try (ScpClient client = new ScpClient(0)) {
            LpException exception = Assertions.assertThrows(
                    LpException.class, () -> client.connectWithPrivateKey("localhost", 22, "john", privateKey));
            Assertions.assertTrue(exception.getMessage().contains(expectedMessage), exception.getMessage());
        }
    }
}
